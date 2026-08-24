# OPIc 실전 시뮬레이터

OPIc 시험 흐름(자기소개 → 콤보 3문제)대로 답변을 녹음하고, 텍스트로 변환해 말하기 습관을 수치로 확인하는 tkinter 데스크톱 앱.

OPIc을 준비하면서 혼자 연습하면 내가 뭐라고 말했는지 남지 않고, `um` 같은 filler word는 스스로 못 잡아낸다는 게 불편해서 만들었다. 이걸로 연습해서 IH를 받았다.

## 기능

- 녹음 → STT 변환 → 스크립트 출력
- 단어 수 / WPM / filler word 횟수 집계, 속도 피드백
- 1분 30초·2분에 색이 바뀌는 타이머, 실시간 볼륨 바
- 일시정지 / 스킵
- 녹음본(wav)과 결과(txt)를 `~/OPIc_Records`에 자동 저장

## 실행

```bash
pip install -r requirements.txt
python opic_practice.py
```

PyAudio 설치가 막히면 윈도우는 `pipwin install pyaudio`, 맥은 `brew install portaudio` 먼저.

## 참고

- STT는 `recognize_google()`을 인증 키 없이 사용 — 무료 공용 엔드포인트라 호출이 몰리면 실패할 수 있고, 음성이 구글 서버로 전송된다. 인터넷 연결 필요.
- 긴 답변은 50초 단위로 나눠 전송. 한 번에 보내면 인식이 통째로 실패하는 경우가 있었다.

Python 3 / tkinter / PyAudio / SpeechRecognition
