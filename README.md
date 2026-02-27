# CWS-Edge
**엣지 AI 감지 서버**

---

## 1. 프로젝트 개요

CWS-Edge는 CCTV 영상 스트림을 실시간으로 분석하여 신호위반 차량을 자동 감지하는 엣지 서버입니다.  
YOLOv8 AI 모델을 사용해 차량 및 신호등을 추적하고, 위반 발생 시 증거 이미지를 캡처하여 중앙 서버(CWS-Server)로 전송합니다.

| 항목 | 내용 |
|------|------|
| 실행 포트 | `5001` |
| 주요 역할 | AI 신호위반 감지, ROI 설정, 증거 캡처, 중앙 서버 전송 |
| AI 모델 | `best.pt` (커스텀) / `yolov8n.pt` (폴백) |
| 감지 대상 | car, truck, bus, motorcycle, traffic_light |
| 로컬 DB | `cws_data.db` (SQLite) |
| 연동 서버 | CWS-Server (EC2, port 5000) |

---

## 2. 시스템 아키텍처

```
  [CCTV/HLS 스트림]
       ↓  영상 수신
  [CWS-Edge :5001]  ←── 엣지 로컬 대시보드 (브라우저)
    - YOLOv8 감지
    - ROI 판정
    - 증거 캡처 저장
       ↓  POST /api/sync/violations
       ↓  (위반 데이터 + 파일명)
  [CWS-Server :5000]  (EC2 중앙 서버)
       ↑  GET /api/get_evidence_file/<filename>
       ↑  (증거 이미지 요청)
```

---

## 3. 파일 구조

```
cws-edge/
├── src/
│   ├── main.py                # Flask 앱 + TrafficManager (핵심)
│   ├── database.py            # SQLite CRUD (roi_settings, violation_logs)
│   ├── network/
│   │   ├── __init__.py
│   │   └── transmitter.py     # DataTransmitter — 중앙 서버 전송 모듈
│   └── detector/
│       ├── __init__.py
│       └── yolo_engine.py
├── resources/
│   └── evidence/              # 위반 증거 이미지 저장 폴더
├── best.pt                    # 커스텀 YOLOv8 모델
└── cws_data.db                # 로컬 SQLite DB
```

---

## 4. 설치 및 실행

### 4-1. 의존성 설치

```bash
pip install flask ultralytics opencv-python requests
```

### 4-2. 설정 변경

`src/main.py` 상단의 아래 두 값을 환경에 맞게 수정하세요.

```python
# 중앙 서버 주소 (EC2 IP 또는 ngrok 주소)
CENTRAL_SERVER_URL = "https://xxxx.ngrok-free.dev"  # ngrok 사용 시

# CCTV 스트리밍 URL
STREAM_URL = "http://210.99.70.120:1935/live/cctv006.stream/playlist.m3u8"
```

### 4-3. 서버 실행

```bash
cd src
python main.py
# → http://0.0.0.0:5001 에서 실행됨
```

---

## 5. ngrok 터널링 설정

> ⚠️ **CWS-Edge가 학교·기관 네트워크 등 사설 IP 환경에 있을 경우**, EC2 중앙 서버가 직접 접근할 수 없습니다.  
> ngrok을 사용해 로컬 포트를 외부에 노출시켜야 합니다.

### 5-1. ngrok 설치 및 인증

[https://ngrok.com/download](https://ngrok.com/download) 에서 Windows용 다운로드 후:

```cmd
ngrok config add-authtoken <your_token>
```

### 5-2. 터널 실행

Flask 서버(`main.py`) 실행 후, **별도 CMD 창**에서:

```cmd
ngrok http 5001

# 출력 예시:
# Forwarding  https://stacey-unjeweled-mindi.ngrok-free.dev -> http://localhost:5001
```

### 5-3. 주의사항

> ⚠️ **ngrok 무료 플랜은 재시작 시마다 주소가 바뀝니다.**  
> 변경될 때마다 CWS-Server의 `app.py`에서 `EDGE_SERVER_URL`을 새 주소로 업데이트하고 Flask를 재시작해야 합니다.

| 상황 | 필요한 조치 |
|------|-------------|
| ngrok 주소 바뀜 | EC2 `app.py` → `EDGE_SERVER_URL` 수정 후 Flask 재시작 |
| 고정 주소 필요 | Cloudflare Tunnel 사용 (무료, 고정 도메인 제공) |
| ngrok 창 닫으면 | 터널 끊김 → 반드시 켜놓은 상태 유지 |

### 5-4. 동시 실행 상태 유지

| CMD 창 | 실행 중인 것 |
|--------|-------------|
| CMD 창 1 | `ngrok http 5001` ← 절대 닫으면 안 됨 |
| CMD 창 2 | `python main.py` |

---

## 6. API 엔드포인트

| Method | Endpoint | 설명 |
|--------|----------|------|
| GET | `/` | 엣지 로컬 대시보드 (영상 + ROI + 로그) |
| GET | `/video_feed` | 실시간 영상 스트림 (MJPEG) |
| GET | `/api/status` | 신호 상태 + 최근 위반 로그 (1초 폴링) |
| POST | `/api/set_roi` | ROI 좌표 저장 (4개 점 필요) |
| GET | `/api/get_evidence_file/<filename>` | 중앙 서버의 이미지 프록시 요청에 응답 |
| GET | `/evidence/<filename>` | 엣지 로컬에서 직접 이미지 확인 |

---

## 7. DB 스키마

### roi_settings

| 컬럼 | 타입 | 설명 |
|------|------|------|
| stream_url | TEXT (PK) | 스트리밍 URL (고유 키) |
| points | TEXT (JSON) | ROI 좌표 배열 `[{px, py}, ...]` |

### violation_logs

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | INTEGER (PK) | 자동 증가 |
| timestamp | DATETIME | 위반 발생 시각 |
| obj_id | INTEGER | YOLO 트래킹 ID |
| image_path | TEXT | 증거 이미지 파일명 |
| stream_url | TEXT | 감지된 스트리밍 URL |

---

## 8. 주요 수정 이력

| 항목 | 내용 |
|------|------|
| `transmitter.py` API 경로 | `/api/v1/update` → `/api/sync/violations` 수정 |
| DataTransmitter 통합 | `main.py`에서 직접 `requests` 호출 → `transmitter` 모듈 사용 |
| `violated_ids` 쿨다운 | `set` → `dict {id: 시각}` 변경, 30초 쿨다운 방식 적용 |
| `send_to_central_server` 제거 | `DataTransmitter.send_violation()`으로 대체 |

---

## 9. 실행 체크리스트

- [ ] `best.pt` 파일이 프로젝트 루트에 있는지 확인
- [ ] `CENTRAL_SERVER_URL`을 실제 EC2 또는 ngrok 주소로 변경
- [ ] `STREAM_URL`을 실제 CCTV HLS 주소로 변경
- [ ] `ngrok http 5001` 실행 (기관 네트워크 사용 시)
- [ ] `python main.py` 실행
- [ ] 브라우저에서 `http://localhost:5001` 접속하여 영상 및 ROI 설정 확인
