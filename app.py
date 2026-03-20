# -*- coding: utf-8 -*-

import sys
sys.stdout.reconfigure(encoding='utf-8')
sys.stderr.reconfigure(encoding='utf-8')

import streamlit as st
from vosk import Model, KaldiRecognizer
import pyaudio
import wave
import json
import asyncio
import edge_tts
import os
import tempfile
from openai import OpenAI
import time

# ------------------ 配置区 ------------------

# 通义千问 API Key
DASHSCOPE_API_KEY = "sk-56037af58d51483ba6a281d47a29c32d"

# 通义千问客户端配置
client = OpenAI(
    api_key=DASHSCOPE_API_KEY,
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
)

# 初始化Vosk模型（全局只加载一次）
if "vosk_model" not in st.session_state:
    try:
        st.session_state.vosk_model = Model(r"C:\vosk-model")
    except Exception as e:
        st.error(f"Vosk模型加载失败：{str(e)}")
        st.stop()

# ------------------ TTS语音合成 ------------------

async def text_to_speech_async(text):
    """异步TTS函数"""
    try:
        # 创建临时文件
        with tempfile.NamedTemporaryFile(delete=False, suffix='.mp3') as tmp_file:
            temp_path = tmp_file.name
        
        # 生成语音
        communicate = edge_tts.Communicate(text, "zh-CN-XiaoxiaoNeural")
        await communicate.save(temp_path)
        
        # 播放语音（使用系统默认播放器）
        if sys.platform == 'win32':
            os.startfile(temp_path)
        else:
            os.system(f'start {temp_path}')
        
        # 等待一下让播放器启动
        await asyncio.sleep(2)
        
        # 删除临时文件
        try:
            os.remove(temp_path)
        except:
            pass
    except Exception as e:
        st.error(f"语音合成失败：{str(e)}")

def text_to_speech(text):
    """同步包装函数"""
    try:
        asyncio.run(text_to_speech_async(text))
    except RuntimeError:
        # 如果事件循环已在运行
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(text_to_speech_async(text))
        loop.close()
    except Exception as e:
        st.error(f"语音播放失败：{str(e)}")

# ------------------ AI问答和录音函数 ------------------

def ask_qwen(question):
    """调用通义千问 AI 回答"""
    try:
        response = client.chat.completions.create(
            model="qwen-turbo",
            messages=[
                {"role": "system", "content": "你是一个专业的无障碍学习助手，回答要简洁易懂，适合语音朗读。"},
                {"role": "user", "content": question}
            ]
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        return f"AI回答失败：{str(e)}"

def record_audio(seconds=8, stop_word="结束"):
    """录音函数，返回录音数据"""
    FORMAT = pyaudio.paInt16
    CHANNELS = 1
    RATE = 16000
    CHUNK = 1024
    
    p = pyaudio.PyAudio()
    stream = p.open(format=FORMAT, channels=CHANNELS,
                    rate=RATE, input=True,
                    frames_per_buffer=CHUNK)
    
    frames = []
    
    # 显示录音进度
    progress_bar = st.progress(0)
    
    for i in range(int(RATE // CHUNK * seconds)):
        data = stream.read(CHUNK)
        frames.append(data)
        
        # 更新进度
        progress = int((i + 1) / (RATE // CHUNK * seconds) * 100)
        progress_bar.progress(progress)
        
        # 实时检测是否说"结束"
        if stop_word and i % 10 == 0:
            rec = KaldiRecognizer(st.session_state.vosk_model, RATE)
            rec.AcceptWaveform(data)
            result = json.loads(rec.PartialResult())
            if stop_word in result.get("partial", ""):
                break
    
    progress_bar.empty()
    stream.stop_stream()
    stream.close()
    p.terminate()
    
    return p, frames, RATE, CHANNELS, FORMAT

# ------------------ 页面主逻辑 ------------------

st.title("无碍学伴 - 双模态无障碍语音助手")

# 模式选择
mode = st.radio(
    "选择交互模式",
    ("🔇 听障模式（实时语音转文字）", "👁 视障模式（语音提问+AI回答+自动朗读）"),
    index=1,
    horizontal=True
)

# 初始化对话历史
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

# ------------------ 视障模式 ------------------

if mode == "👁 视障模式（语音提问+AI回答+自动朗读）":
    st.subheader("👁 视障语音助手")
    st.info("点击按钮说话，8秒后自动识别并朗读回答")
    
    # 显示历史对话
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
    
    # 创建两列布局
    col1, col2 = st.columns(2)
    
    with col1:
        # 录音识别按钮
        if st.button("🎤 点击说话（8秒）", use_container_width=True):
            # 录音
            with st.spinner("🎤 聆听中...（请说话）"):
                try:
                    p, frames, RATE, CHANNELS, FORMAT = record_audio(8)
                except Exception as e:
                    st.error(f"录音失败：{str(e)}")
                    st.stop()
            
            # 识别
            with st.spinner("🔊 识别中..."):
                try:
                    # 保存临时录音文件
                    TEMP_WAV = "temp_question.wav"
                    wf = wave.open(TEMP_WAV, 'wb')
                    wf.setnchannels(CHANNELS)
                    wf.setsampwidth(p.get_sample_size(FORMAT))
                    wf.setframerate(RATE)
                    wf.writeframes(b''.join(frames))
                    wf.close()
                    
                    # 语音识别
                    wf = wave.open(TEMP_WAV, "rb")
                    rec = KaldiRecognizer(st.session_state.vosk_model, RATE)
                    result_text = ""
                    
                    while True:
                        data = wf.readframes(4000)
                        if len(data) == 0:
                            break
                        if rec.AcceptWaveform(data):
                            result = json.loads(rec.Result())
                            result_text += result.get("text", "") + " "
                    
                    # 获取最终结果
                    final_result = json.loads(rec.FinalResult())
                    result_text += final_result.get("text", "")
                    
                    # 清理临时文件
                    wf.close()
                    if os.path.exists(TEMP_WAV):
                        os.remove(TEMP_WAV)
                        
                except Exception as e:
                    st.error(f"识别失败：{str(e)}")
                    st.stop()
            
            # 处理识别结果
            if result_text.strip():
                st.success(f"✅ 识别到：{result_text}")
                
                # 添加到对话历史
                st.session_state.chat_history.append({"role": "user", "content": result_text})
                
                # 获取AI回答
                with st.spinner("🤔 AI思考中..."):
                    answer = ask_qwen(result_text)
                
                # 显示回答
                st.session_state.chat_history.append({"role": "assistant", "content": answer})
                
                # 朗读回答
                with st.spinner("🔊 正在朗读..."):
                    text_to_speech(answer)
                
                st.success("✅ 回答完成")
                time.sleep(1)
                st.rerun()
            else:
                st.warning("⚠️ 没有识别到语音，请重试")
    
    with col2:
        if st.button("🧹 清空对话", use_container_width=True):
            st.session_state.chat_history = []
            st.rerun()
# ------------------ 听障模式 ------------------

elif mode == "🔇 听障模式（实时语音转文字）":
    st.subheader("🔇 听障语音转文字")
    st.info("实时将语音转为文字，方便听障用户阅读")
    
    if "transcript_text" not in st.session_state:
        st.session_state.transcript_text = ""
    
    col1, col2, col3 = st.columns(3)
    
    with col1:
        if st.button("🎙️ 开始录音（30秒）", use_container_width=True):
            with st.spinner("🎤 正在录音...（说'结束'提前停止）"):
                try:
                    p, frames, RATE, CHANNELS, FORMAT = record_audio(30, "结束")
                except Exception as e:
                    st.error(f"录音失败：{str(e)}")
                    st.stop()
            
            with st.spinner("🔊 转换文字中..."):
                try:
                    # 保存临时录音文件
                    TEMP_WAV = "temp_transcript.wav"
                    wf = wave.open(TEMP_WAV, 'wb')
                    wf.setnchannels(CHANNELS)
                    wf.setsampwidth(p.get_sample_size(FORMAT))
                    wf.setframerate(RATE)
                    wf.writeframes(b''.join(frames))
                    wf.close()
                    
                    # 语音识别
                    wf = wave.open(TEMP_WAV, "rb")
                    rec = KaldiRecognizer(st.session_state.vosk_model, RATE)
                    result_text = ""
                    
                    while True:
                        data = wf.readframes(4000)
                        if len(data) == 0:
                            break
                        if rec.AcceptWaveform(data):
                            result = json.loads(rec.Result())
                            if result.get("text"):
                                result_text += result.get("text", "") + "\n"
                    
                    # 获取最终结果
                    final_result = json.loads(rec.FinalResult())
                    if final_result.get("text"):
                        result_text += final_result.get("text", "")
                    
                    # 清理临时文件
                    wf.close()
                    if os.path.exists(TEMP_WAV):
                        os.remove(TEMP_WAV)
                    
                    if result_text.strip():
                        st.session_state.transcript_text = result_text
                        st.success("✅ 转换完成")
                    else:
                        st.warning("⚠️ 没有识别到语音")
                        
                except Exception as e:
                    st.error(f"识别失败：{str(e)}")
    
    with col2:
        if st.button("📋 复制内容", use_container_width=True):
            if st.session_state.transcript_text:
                st.write("已复制到剪贴板（需要手动Ctrl+C）")
                st.code(st.session_state.transcript_text)
            else:
                st.warning("没有内容可复制")
    
    with col3:
        if st.button("🗑️ 清空内容", use_container_width=True):
            st.session_state.transcript_text = ""
            st.rerun()
    
    # 显示转写结果
    st.text_area(
        "📝 转写结果",
        st.session_state.transcript_text,
        height=300,
        placeholder="这里将显示识别出的文字..."
    )