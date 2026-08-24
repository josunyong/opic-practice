"""
OPIc 실전 시뮬레이터

실제 시험 흐름(자기소개 워밍업 -> 3문제 콤보)에 맞춰 답변을 녹음하고,
Google STT로 텍스트 변환한 뒤 단어 수 / WPM / filler word를 자동 집계한다.
녹음본(wav)과 결과 스크립트(txt)는 ~/OPIc_Records 에 저장된다.

실행:
    python opic_practice.py

의존성:
    SpeechRecognition, PyAudio  (requirements.txt 참고)

참고:
    음성 인식은 SpeechRecognition의 recognize_google()을 별도 인증 키 없이 사용한다.
    무료 공용 엔드포인트라 호출량이 많으면 일시적으로 막힐 수 있고,
    녹음된 음성은 변환을 위해 구글 서버로 전송된다.
"""

import tkinter as tk
from tkinter import scrolledtext, filedialog, messagebox
from tkinter import ttk
import speech_recognition as sr
import threading
import datetime
import pyaudio
import wave
import struct
import math
import os
import re
import logging
import time

# 로그 설정 (디버깅용)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

# ──────────────────────────────────────────
# 설정값
# ──────────────────────────────────────────
CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000             # Google STT 권장 샘플레이트
CHUNK_DURATION_SEC = 50  # Google STT 안정성을 위해 50초 단위로 분할 전송
SAVE_DIR = os.path.join(os.path.expanduser("~"), "OPIc_Records")
FILLER_WORDS = {"um", "uh", "ah", "er", "like", "you know", "basically", "actually", "so", "well"}

# ──────────────────────────────────────────
# UI 컬러 팔레트 (OPIc LISA 스타일 모던 테마)
# ──────────────────────────────────────────
BG_MAIN = "#F4F7F6"         # 전체 배경 (연한 그레이블루)
BG_CARD = "#FFFFFF"         # 카드/프레임 배경 (화이트)
TEXT_MAIN = "#2D3748"       # 기본 텍스트 (다크 그레이)
TEXT_SUB = "#718096"        # 보조 텍스트 (미디엄 그레이)
ACCENT_COLOR = "#FF7A00"    # 강조 컬러 (오렌지)

COLOR_ON = "#FF6B6B"        # 녹음 버튼 (소프트 레드)
COLOR_PAUSE = "#FDCB6E"     # 일시정지 버튼 (소프트 옐로우)
COLOR_RESUME = "#A8E6CF"    # 재개 버튼 (소프트 민트)
COLOR_SKIP = "#E2E8F0"      # 스킵 버튼 (라이트 그레이)
COLOR_FINISH = "#4D96FF"    # 종료 버튼 (소프트 블루)

class OpicSimulator:
    def __init__(self, root):
        self.root = root
        self.root.title("OPIc 실전 시뮬레이터 (워밍업 + 콤보 훈련용)")
        self.root.geometry("600x820")
        self.root.resizable(False, False)
        self.root.configure(bg=BG_MAIN)

        self.is_recording = False
        self.recognizer = sr.Recognizer()
        self.record_start_time = None
        self.timer_id = None
        
        self.is_paused = False
        self.is_skipped = False
        self.pause_start_time = None
        self.total_paused_time = datetime.timedelta(0)
        
        self.is_self_intro = True
        self.self_intro_timestamp = None
        self.combo_step = 1
        self.combo_data = []
        self.combo_timestamp = None

        os.makedirs(SAVE_DIR, exist_ok=True)

        # 프로그레스바 테마 설정
        style = ttk.Style()
        style.theme_use('clam')
        style.configure("TProgressbar", background=ACCENT_COLOR, troughcolor="#E2E8F0", borderwidth=0, thickness=8)

        self._build_ui()

    # ──────────────────────────────────────
    # UI 구성 (모던 스타일 적용)
    # ──────────────────────────────────────
    def _build_ui(self):
        # 1. 헤더 영역 (흰색 배경 카드)
        header_frame = tk.Frame(self.root, bg=BG_CARD, pady=15)
        header_frame.pack(fill=tk.X, side=tk.TOP, pady=(0, 15))
        
        tk.Label(header_frame, text="🎙️ OPIc 실전 시뮬레이터",
                 font=("맑은 고딕", 18, "bold"), bg=BG_CARD, fg=TEXT_MAIN).pack()

        self.combo_label = tk.Label(header_frame, text="🎯 1번 문제: 자기소개 (입풀기 워밍업)", 
                                    font=("맑은 고딕", 11, "bold"), bg=BG_CARD, fg=ACCENT_COLOR)
        self.combo_label.pack(pady=(5, 0))

        # 2. 질문 입력 영역
        q_frame = tk.Frame(self.root, bg=BG_MAIN)
        q_frame.pack(pady=5, padx=20, fill=tk.X)
        
        tk.Label(q_frame, text="📝 질문:", font=("맑은 고딕", 10, "bold"), bg=BG_MAIN, fg=TEXT_MAIN).pack(side=tk.LEFT)
        
        self.question_entry = tk.Entry(q_frame, font=("맑은 고딕", 11), width=38, 
                                       relief="flat", highlightthickness=1, highlightbackground="#CBD5E0", highlightcolor=ACCENT_COLOR)
        self.question_entry.pack(side=tk.LEFT, padx=10, fill=tk.X, expand=True, ipady=4)
        self.question_entry.insert(0, "예) 자기소개 (Tell me about yourself)")
        self.question_entry.bind("<FocusIn>", self._clear_placeholder)

        # 3. 타이머 영역
        timer_frame = tk.Frame(self.root, bg=BG_MAIN)
        timer_frame.pack(pady=10)
        self.timer_label = tk.Label(timer_frame, text="00:00", font=("Consolas", 32, "bold"), bg=BG_MAIN, fg=TEXT_MAIN)
        self.timer_label.pack()

        # 4. 볼륨 레벨 바
        vol_frame = tk.Frame(self.root, bg=BG_MAIN)
        vol_frame.pack(pady=(0, 15))
        tk.Label(vol_frame, text="🔊", font=("Arial", 12), bg=BG_MAIN).pack(side=tk.LEFT, padx=(0, 8))
        self.volume_bar = ttk.Progressbar(vol_frame, length=350, mode="determinate", maximum=100, style="TProgressbar")
        self.volume_bar.pack(side=tk.LEFT)

        # 5. 컨트롤 버튼 영역 (Flat 스타일)
        btn_frame = tk.Frame(self.root, bg=BG_MAIN)
        btn_frame.pack(pady=5)

        button_font = ("맑은 고딕", 11, "bold")
        
        self.btn_on = tk.Button(btn_frame, text="ON\n(녹음 시작)", bg=COLOR_ON, fg="white",
                                width=11, height=2, font=button_font, relief="flat", cursor="hand2",
                                activebackground="#FF5252", activeforeground="white",
                                command=self.start_recording)
        self.btn_on.grid(row=0, column=0, padx=8)

        self.btn_pause = tk.Button(btn_frame, text="PAUSE\n(일시정지)", bg=COLOR_PAUSE, fg=TEXT_MAIN,
                                   width=11, height=2, font=button_font, relief="flat", cursor="hand2", state=tk.DISABLED,
                                   activebackground="#F3B63A",
                                   command=self.toggle_pause)
        self.btn_pause.grid(row=0, column=1, padx=8)

        self.btn_skip = tk.Button(btn_frame, text="SKIP\n(다음 문제)", bg=COLOR_SKIP, fg=TEXT_MAIN,
                                  width=11, height=2, font=button_font, relief="flat", cursor="hand2", state=tk.DISABLED,
                                  activebackground="#CBD5E0",
                                  command=self.skip_recording)
        self.btn_skip.grid(row=0, column=2, padx=8)

        self.btn_finish = tk.Button(btn_frame, text="FINISH\n(녹음 종료)", bg=COLOR_FINISH, fg="white",
                                    width=11, height=2, font=button_font, relief="flat", cursor="hand2", state=tk.DISABLED,
                                    activebackground="#3A78D0", activeforeground="white",
                                    command=self.stop_recording)
        self.btn_finish.grid(row=0, column=3, padx=8)

        # 6. 상태 라벨
        self.status_label = tk.Label(self.root, text="준비 완료. ON 버튼을 눌러 에바에게 인사를 건네보세요!",
                                     font=("맑은 고딕", 10), bg=BG_MAIN, fg=TEXT_SUB)
        self.status_label.pack(pady=15)

        # 7. 결과 텍스트 창 (모던 프레임으로 감싸기)
        text_frame = tk.Frame(self.root, bg=BG_CARD, bd=1, relief="flat", highlightthickness=1, highlightbackground="#CBD5E0")
        text_frame.pack(pady=5, padx=20, fill=tk.BOTH, expand=True)
        
        self.text_area = scrolledtext.ScrolledText(text_frame, width=56, height=10, font=("Consolas", 11), 
                                                   bg=BG_CARD, fg=TEXT_MAIN, relief="flat", bd=0)
        self.text_area.pack(padx=10, pady=10, fill=tk.BOTH, expand=True)

        # 8. 피드백 통계 라벨
        self.stats_label = tk.Label(self.root, text="", font=("맑은 고딕", 10, "bold"), bg=BG_MAIN, fg="#3182CE",
                                    justify=tk.LEFT, anchor="w", wraplength=550)
        self.stats_label.pack(padx=25, anchor="w", fill=tk.X, pady=(0, 10))

        # 9. 하단 버튼 영역
        bottom_frame = tk.Frame(self.root, bg=BG_MAIN)
        bottom_frame.pack(pady=(0, 20))
        
        bottom_btn_style = {"font": ("맑은 고딕", 9), "bg": "#FFFFFF", "fg": TEXT_MAIN, 
                            "relief": "flat", "highlightthickness": 1, "highlightbackground": "#CBD5E0", "cursor": "hand2"}

        tk.Button(bottom_frame, text="📋 답변 전체 복사", command=self._copy_for_grading, **bottom_btn_style).pack(side=tk.LEFT, padx=6, ipady=3, ipadx=5)
        tk.Button(bottom_frame, text="📂 저장 폴더 열기", command=self._open_save_dir, **bottom_btn_style).pack(side=tk.LEFT, padx=6, ipady=3, ipadx=5)
        tk.Button(bottom_frame, text="📄 기록 불러오기", command=self._load_history, **bottom_btn_style).pack(side=tk.LEFT, padx=6, ipady=3, ipadx=5)


    # ──────────────────────────────────────
    # 기능 로직
    # ──────────────────────────────────────
    def _clear_placeholder(self, event):
        if self.question_entry.get().startswith("예)"):
            self.question_entry.delete(0, tk.END)

    def _get_question(self):
        q = self.question_entry.get().strip()
        if q.startswith("예)"):
            return ""
        return q

    def _copy_for_grading(self):
        answer = self.text_area.get(1.0, tk.END).strip()
        if not answer:
            self.status_label.config(text="⚠️ 복사할 답변이 없습니다.", fg=ACCENT_COLOR)
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(answer)
        self.status_label.config(text="📋 클립보드에 복사됨! AI에 붙여넣기 하세요.", fg="#805AD5")

    def _update_timer(self):
        if not self.is_recording:
            return
            
        if self.is_paused:
            self.timer_id = self.root.after(500, self._update_timer)
            return

        elapsed = datetime.datetime.now() - self.record_start_time - self.total_paused_time
        total_sec = int(elapsed.total_seconds())
        minutes, seconds = divmod(total_sec, 60)
        self.timer_label.config(text=f"{minutes:02d}:{seconds:02d}")

        # 답변 길이에 따라 타이머 색을 바꿔 시각적으로 경고한다
        if total_sec >= 120:      # 2분 초과 - 실전 답변 권장 길이 상한
            self.timer_label.config(fg="#E53E3E")
        elif total_sec >= 90:     # 1분 30초 - 슬슬 마무리할 구간
            self.timer_label.config(fg="#DD6B20")
        else:
            self.timer_label.config(fg=TEXT_MAIN)

        self.timer_id = self.root.after(500, self._update_timer)

    def _stop_timer(self):
        if self.timer_id:
            self.root.after_cancel(self.timer_id)
            self.timer_id = None

    @staticmethod
    def _rms(data):
        """오디오 청크의 음량을 0~100 사이 값으로 환산한다 (볼륨 바 표시용)."""
        try:
            count = len(data) // 2  # int16이므로 바이트 수의 절반이 샘플 개수
            if count == 0:
                return 0
            shorts = struct.unpack(f"<{count}h", data)
            sum_sq = sum(s * s for s in shorts)
            rms = math.sqrt(sum_sq / count)
            # 32768 = int16 최대값. 실제 말소리 RMS가 최대값에 한참 못 미쳐
            # 바가 거의 안 움직이므로 300을 곱해 감도를 보정했다.
            level = min(int(rms / 32768 * 300), 100)
            return level
        except Exception:
            return 0

    def _update_volume(self, level):
        self.volume_bar["value"] = level

    def toggle_pause(self):
        if not self.is_recording:
            return
            
        if self.is_paused:
            self.is_paused = False
            pause_duration = datetime.datetime.now() - self.pause_start_time
            self.total_paused_time += pause_duration
            
            self.btn_pause.config(text="PAUSE\n(일시정지)", bg=COLOR_PAUSE)
            self.btn_finish.config(state=tk.NORMAL)
            self.status_label.config(text="🔴 녹음 재개됨!", fg="#E53E3E")
        else:
            self.is_paused = True
            self.pause_start_time = datetime.datetime.now()
            
            self.btn_pause.config(text="RESUME\n(녹음 재개)", bg=COLOR_RESUME)
            self.btn_finish.config(state=tk.DISABLED)
            self.status_label.config(text="⏸️ 녹음이 일시정지되었습니다. 준비되면 재개하세요.", fg="#DD6B20")
            self.root.after(0, self._update_volume, 0)

    def skip_recording(self):
        if not self.is_recording:
            return
            
        self.is_recording = False
        self.is_skipped = True
        self.is_paused = False
        self._stop_timer()
        
        self.btn_on.config(state=tk.NORMAL)
        self.btn_pause.config(text="PAUSE\n(일시정지)", bg=COLOR_PAUSE, state=tk.DISABLED)
        self.btn_skip.config(state=tk.DISABLED)
        self.btn_finish.config(state=tk.DISABLED)
        self.root.after(0, self._update_volume, 0)
        
        question = self._get_question()
        
        if self.is_self_intro:
            self.text_area.insert(tk.END, f"[자기소개] {question if question else 'Tell me about yourself.'}\n")
            self.text_area.insert(tk.END, "[사용자에 의해 스킵됨]\n\n")
            
            self.is_self_intro = False
            self.combo_label.config(text="🎯 현재 콤보 진행도: 1 / 3", fg="#3182CE")
            self.question_entry.delete(0, tk.END)
            self.question_entry.insert(0, "예) 공원에 대한 질문")
            self.status_label.config(text="⏭️ 자기소개 스킵됨! 첫 번째 콤보(1/3) 질문을 적고 시작하세요.", fg="#38A169")
        else:
            self.text_area.insert(tk.END, f"[Part {self.combo_step} 질문] {question}\n")
            self.text_area.insert(tk.END, "[사용자에 의해 스킵됨]\n\n")

            self.combo_data.append({
                "step": self.combo_step,
                "question": question,
                "text": "[사용자에 의해 스킵됨]",
                "stats": "스킵된 문제입니다.",
                "elapsed": 0
            })

            if self.combo_step < 3:
                self.combo_step += 1
                self.combo_label.config(text=f"🎯 현재 콤보 진행도: {self.combo_step} / 3")
                self.status_label.config(text=f"⏭️ {self.combo_step-1}번 문제 스킵됨! 다음 문제를 메모하고 시작하세요.", fg="#38A169")
                self.question_entry.delete(0, tk.END)
            else:
                self._save_combo_file()
                
    def start_recording(self):
        self.is_paused = False
        self.is_skipped = False
        self.total_paused_time = datetime.timedelta(0)
        self.pause_start_time = None

        if self.is_self_intro:
            self.text_area.delete(1.0, tk.END)
            self.self_intro_timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            self.status_label.config(text="🔴 [자기소개] 녹음 중... 가볍게 입을 풀어보세요!", fg="#E53E3E")
        else:
            if self.combo_step == 1:
                self.text_area.delete(1.0, tk.END)
                self.combo_timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            else:
                self.text_area.insert(tk.END, "\n" + "─"*40 + "\n\n")
            self.status_label.config(text=f"🔴 [Part {self.combo_step}] 녹음 중... 편하게 말씀하세요!", fg="#E53E3E")
            
        self.btn_on.config(state=tk.DISABLED)
        self.btn_pause.config(state=tk.NORMAL)
        self.btn_skip.config(state=tk.NORMAL)
        self.btn_finish.config(state=tk.NORMAL)
        self.stats_label.config(text="")
        
        self.is_recording = True
        self.record_start_time = datetime.datetime.now()

        self._update_timer()
        threading.Thread(target=self._record_audio, daemon=True).start()

    def _record_audio(self):
        p = pyaudio.PyAudio()
        sample_width = p.get_sample_size(FORMAT)

        try:
            stream = p.open(format=FORMAT, channels=CHANNELS, rate=RATE,
                            input=True, frames_per_buffer=CHUNK)
        except OSError as e:
            logger.error("마이크를 열 수 없습니다: %s", e)
            self.root.after(0, self._on_mic_error)
            p.terminate()
            return

        frames = []

        while self.is_recording:
            if self.is_paused:
                time.sleep(0.1)
                continue
                
            try:
                data = stream.read(CHUNK, exception_on_overflow=False)
                frames.append(data)
                level = self._rms(data)
                self.root.after(0, self._update_volume, level)
            except IOError as e:
                logger.warning("오디오 읽기 오류 (계속 진행): %s", e)

        stream.stop_stream()
        stream.close()
        p.terminate()

        self.root.after(0, self._update_volume, 0)
        
        if self.is_skipped:
            return

        if not frames:
            self.root.after(0, self._on_empty_recording)
            return

        try:
            if self.is_self_intro:
                wav_filename = os.path.join(SAVE_DIR, f"OPIc_SelfIntro_{self.self_intro_timestamp}.wav")
            else:
                wav_filename = os.path.join(SAVE_DIR, f"OPIc_Combo_{self.combo_timestamp}_Part{self.combo_step}.wav")

            with wave.open(wav_filename, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(sample_width)
                wf.setframerate(RATE)
                wf.writeframes(b"".join(frames))

            self.root.after(0, self._transcribe_audio, wav_filename)
        except Exception as e:
            logger.error("파일 저장 실패: %s", e)
            self.root.after(0, self._on_save_error)

    def stop_recording(self):
        if not self.is_recording:
            return
        self.is_recording = False
        self._stop_timer()
        
        self.btn_on.config(state=tk.NORMAL)
        self.btn_pause.config(state=tk.DISABLED, text="PAUSE\n(일시정지)", bg=COLOR_PAUSE)
        self.btn_skip.config(state=tk.DISABLED)
        self.btn_finish.config(state=tk.DISABLED)
        self.status_label.config(text="⏳ 텍스트로 변환 중... 잠시만 기다려주세요.", fg="#3182CE")

    def _transcribe_audio(self, wav_path):
        threading.Thread(target=self._transcribe_worker, args=(wav_path,), daemon=True).start()

    def _transcribe_worker(self, wav_path):
        """wav 파일을 50초 단위로 잘라 STT에 넘기고 결과를 이어 붙인다.

        긴 음성을 한 번에 보내면 인식이 통째로 실패하는 경우가 있어 분할 처리한다.
        UI가 멈추지 않도록 별도 스레드에서 실행된다.
        """
        try:
            texts = []
            with sr.AudioFile(wav_path) as source:
                total_duration = source.DURATION
                offset = 0.0

                while offset < total_duration:
                    remaining = total_duration - offset
                    duration = min(CHUNK_DURATION_SEC, remaining)
                    audio_data = self.recognizer.record(source, duration=duration)
                    offset += duration

                    try:
                        text = self.recognizer.recognize_google(audio_data, language="en-US")
                        texts.append(text)
                    except sr.UnknownValueError:
                        pass
                    except sr.RequestError as e:
                        self.root.after(0, self._show_result, "[오류: 구글 서비스 연결 실패.]", wav_path)
                        return

            if texts:
                full_text = " ".join(texts)
                self.root.after(0, self._show_result, full_text, wav_path)
            else:
                self.root.after(0, self._show_result, "[오류: 음성을 명확하게 인식하지 못했습니다.]", wav_path)
        except Exception as e:
            logger.error("트랜스크립션 중 오류: %s", e)

    def _show_result(self, text, wav_path):
        question = self._get_question()
        if self.record_start_time:
            elapsed = datetime.datetime.now() - self.record_start_time - self.total_paused_time
            elapsed_sec = int(elapsed.total_seconds())
        else:
            elapsed_sec = 0
            
        stats = self._analyze_response(text, elapsed_sec)
        
        if self.is_self_intro:
            self.text_area.insert(tk.END, f"[자기소개] {question if question else 'Tell me about yourself.'}\n")
            self.text_area.insert(tk.END, f"{text}\n")
            self.stats_label.config(text=stats)
            
            if not text.startswith("[오류"):
                txt_filename = os.path.join(SAVE_DIR, f"OPIc_SelfIntro_{self.self_intro_timestamp}.txt")
                try:
                    with open(txt_filename, "w", encoding="utf-8") as f:
                        f.write("=== OPIc 자기소개 워밍업 ===\n\n")
                        f.write(f"▶ [질문] {question if question else 'Tell me about yourself.'}\n")
                        f.write(f"[녹음 시간: {elapsed_sec}초]\n")
                        f.write(f"[통계]\n{stats}\n\n")
                        f.write(f"[답변 스크립트]\n{text}\n")
                        
                    self.status_label.config(text="🎉 입풀기 완료! 첫 번째 콤보(1/3) 질문을 적고 시작하세요.", fg="#38A169")
                except OSError as e:
                    logger.error("자기소개 저장 실패: %s", e)
                
                self.is_self_intro = False
                self.combo_label.config(text="🎯 현재 콤보 진행도: 1 / 3", fg="#3182CE")
                self.question_entry.delete(0, tk.END)
                self.question_entry.insert(0, "예) 공원에 대한 질문")
            else:
                self.status_label.config(text="❌ 변환 실패. 다시 시도해주세요.", fg="#E53E3E")

        else:
            self.text_area.insert(tk.END, f"[Part {self.combo_step} 질문] {question}\n")
            self.text_area.insert(tk.END, f"{text}\n")
            self.stats_label.config(text=stats)

            if text.startswith("[오류"):
                self.status_label.config(text="❌ 변환 실패. 다시 시도해주세요.", fg="#E53E3E")
            else:
                self.combo_data.append({
                    "step": self.combo_step,
                    "question": question,
                    "text": text,
                    "stats": stats,
                    "elapsed": elapsed_sec
                })

                if self.combo_step < 3:
                    self.combo_step += 1
                    self.combo_label.config(text=f"🎯 현재 콤보 진행도: {self.combo_step} / 3")
                    self.status_label.config(text=f"✅ 변환 완료! 다음 {self.combo_step}번째 문제를 메모하고 ON을 누르세요.", fg="#38A169")
                    self.question_entry.delete(0, tk.END)
                else:
                    self._save_combo_file()
                    
        self.btn_on.config(state=tk.NORMAL)

    def _save_combo_file(self):
        txt_filename = os.path.join(SAVE_DIR, f"OPIc_Combo_Full_{self.combo_timestamp}.txt")
        try:
            with open(txt_filename, "w", encoding="utf-8") as f:
                f.write("=== OPIc 실전 콤보 세트 (3문제) ===\n\n")
                for data in self.combo_data:
                    f.write(f"▶ [Part {data['step']} 질문] {data['question']}\n")
                    f.write(f"[녹음 시간: {data['elapsed']}초]\n")
                    f.write(f"[통계]\n{data['stats']}\n\n")
                    f.write(f"[답변 스크립트]\n{data['text']}\n")
                    f.write("-" * 40 + "\n\n")
            
            self.status_label.config(text="🎉 콤보 세트 완료! 통합 텍스트 파일이 저장되었습니다.", fg="#805AD5")
        except OSError as e:
            logger.error("파일 병합 저장 실패: %s", e)
            self.status_label.config(text="✅ 콤보 완료 (텍스트 파일 저장 실패)", fg="#DD6B20")
        
        self.combo_step = 1
        self.combo_label.config(text=f"🎯 현재 콤보 진행도: {self.combo_step} / 3")
        self.combo_data.clear()

    @staticmethod
    def _analyze_response(text, elapsed_sec):
        """변환된 답변에서 단어 수, 말하기 속도(WPM), filler word 사용을 집계한다."""
        words = text.split()
        word_count = len(words)
        minutes, seconds = divmod(elapsed_sec, 60)

        text_lower = text.lower()
        filler_counts = {}
        for fw in FILLER_WORDS:
            count = len(re.findall(rf"\b{re.escape(fw)}\b", text_lower))
            if count > 0:
                filler_counts[fw] = count
        total_fillers = sum(filler_counts.values())

        wpm = round(word_count / (elapsed_sec / 60), 1) if elapsed_sec > 0 else 0

        lines = [
            f"📊 단어 수: {word_count}개 | 응답 시간: {minutes}분 {seconds}초 | 속도: {wpm} WPM"
        ]
        if filler_counts:
            detail = ", ".join(f'"{k}"×{v}' for k, v in filler_counts.items())
            lines.append(f"⚠️ Filler words ({total_fillers}회): {detail}")
        else:
            lines.append("👍 Filler words 없음!")

        if wpm > 0:
            if wpm < 80:
                lines.append("💡 Tip: 조금 더 빠르게 말해보세요. (원어민 평균 120~150 WPM)")
            elif wpm > 180:
                lines.append("💡 Tip: 속도가 너무 빠릅니다. 천천히 명확하게 발음하세요.")

        return "\n".join(lines)

    def _on_mic_error(self):
        self.is_recording = False
        self._stop_timer()
        self.btn_on.config(state=tk.NORMAL)
        self.btn_finish.config(state=tk.DISABLED)
        self.status_label.config(text="❌ 마이크를 찾을 수 없습니다.", fg="#E53E3E")

    def _on_empty_recording(self):
        self.btn_on.config(state=tk.NORMAL)
        self.btn_finish.config(state=tk.DISABLED)
        self.status_label.config(text="❌ 녹음된 내용이 없습니다.", fg="#E53E3E")

    def _on_save_error(self):
        self.btn_on.config(state=tk.NORMAL)
        self.btn_finish.config(state=tk.DISABLED)
        self.status_label.config(text="❌ 녹음 파일 저장에 실패했습니다.", fg="#E53E3E")

    def _open_save_dir(self):
        if os.name == "nt":
            os.startfile(SAVE_DIR)
        elif os.name == "posix":
            import subprocess
            subprocess.Popen(["xdg-open", SAVE_DIR])

    def _load_history(self):
        filepath = filedialog.askopenfilename(
            initialdir=SAVE_DIR,
            title="이전 기록 선택",
            filetypes=[("텍스트 파일", "*.txt"), ("모든 파일", "*.*")]
        )
        if not filepath:
            return
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                content = f.read()
            self.text_area.delete(1.0, tk.END)
            self.text_area.insert(tk.END, content)
            self.status_label.config(
                text=f"📄 불러옴: {os.path.basename(filepath)}", fg="#805AD5")
        except Exception as e:
            messagebox.showerror("오류", f"파일을 열 수 없습니다.\n{e}")

if __name__ == "__main__":
    root = tk.Tk()
    app = OpicSimulator(root)
    root.mainloop()