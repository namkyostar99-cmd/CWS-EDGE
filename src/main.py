import cv2
import os
import numpy as np
import requests
from datetime import datetime
from flask import Flask, Response, send_from_directory
from threading import Thread, Lock
from ultralytics import YOLO

# --- [설정 및 초기화] ---
EC2_IP = "3.39.71.168"
SERVER_URL = f"http://{EC2_IP}:5000/api/v1/update"
# 실제 외부에서 접속 가능한 본인의 IP를 적으세요 (예: http://1.2.3.4:5001)
EDGE_PUBLIC_URL = "http://[내_PC의_공인_IP]:5001"

app = Flask(__name__)
EVIDENCE_DIR = os.path.join(os.getcwd(), "resources", "evidence")
os.makedirs(EVIDENCE_DIR, exist_ok=True)

output_frame = None
lock = Lock()

# --- [Traffic Manager: 탐지 및 전송 로직] ---

class TrafficManager:
    def __init__(self, model_path):
        self.model = YOLO(model_path)
        # ROI 설정 (사다리꼴 영역 좌표)
        self.roi_points = np.array([[300, 500], [980, 500], [1200, 720], [100, 720]], dtype=np.int32)
        self.violated_ids = set()
        self.current_signal = "RED"

    def process_loop(self):
        global output_frame
        cap = cv2.VideoCapture("http://210.99.70.120:1935/live/cctv006.stream/playlist.m3u8") # 카메라 인덱스 또는 파일 경로
        
        while cap.isOpened():
            success, frame = cap.read()
            if not success: break

            results = self.model.track(frame, persist=True, verbose=False)
            
            if results[0].boxes.id is not None:
                boxes = results[0].boxes.xyxy.cpu().numpy()
                ids = results[0].boxes.id.cpu().numpy().astype(int)
                
                for box, tid in zip(boxes, ids):
                    x1, y1, x2, y2 = map(int, box)
                    cx, cy = (x1 + x2) // 2, y2

                    # ROI 판별
                    is_inside = cv2.pointPolygonTest(self.roi_points, (float(cx), float(cy)), False) >= 0

                    if self.current_signal == "RED" and is_inside and tid not in self.violated_ids:
                        self.violated_ids.add(tid)
                        # 비동기 전송으로 분석 흐름 방해 방지
                        Thread(target=self.handle_violation, args=(frame.copy(), tid)).start()

                    # 시각화
                    color = (0, 0, 255) if tid in self.violated_ids else (0, 255, 0)
                    cv2.rectangle(frame, (x1, y1), (x2, y2), color, 2)
                    cv2.putText(frame, f"ID:{tid}", (x1, y1-10), 0, 0.6, color, 2)

            # ROI 가이드 라인
            cv2.polylines(frame, [self.roi_points], True, (0, 255, 255), 2)
            cv2.putText(frame, f"Signal: {self.current_signal}", (30, 40), 0, 1, (0,0,255), 2)

            with lock:
                output_frame = frame.copy()

    def handle_violation(self, frame, tid):
        now = datetime.now()
        ts = now.strftime('%Y-%m-%d %H:%M:%S')
        fname = f"v_{tid}_{now.strftime('%H%M%S')}.jpg"
        fpath = os.path.join(EVIDENCE_DIR, fname)
        
        cv2.imwrite(fpath, frame)
        evidence_page_url = f"{EDGE_PUBLIC_URL}/evidence/{fname}"
        
        print(f"🚨 위반 탐지 [ID:{tid}] -> {evidence_page_url}")

        try:
            requests.post(SERVER_URL, json={
                "track_id": int(tid),
                "timestamp": ts,
                "url": evidence_page_url
            }, timeout=3)
        except Exception as e:
            print(f"❌ 서버 전송 실패: {e}")

# --- [Flask Routes: 영상 송출 및 호스팅] ---

def gen_frames():
    global output_frame
    while True:
        with lock:
            if output_frame is None: continue
            ret, buffer = cv2.imencode('.jpg', output_frame)
            if not ret: continue
            frame_bytes = buffer.tobytes()
        yield (b'--frame\r\n' b'Content-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')

@app.route('/video_feed')
def video_feed():
    return Response(gen_frames(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/evidence/<filename>')
def evidence_viewer(filename):
    # 각 사진마다 페이지를 만드는 대신, 템플릿 스트링으로 즉시 생성
    return f"""
    <body style="background:#111; color:white; text-align:center; font-family:sans-serif;">
        <h2>Violation Evidence (ID: {filename.split('_')[1]})</h2>
        <img src="/storage/{filename}" style="max-width:90%; border:3px solid red;">
        <p>Evidence ID: {filename}</p>
        <button onclick="window.close()" style="padding:10px 20px;">Close Window</button>
    </body>
    """

@app.route('/storage/<path:filename>')
def get_file(filename):
    return send_from_directory(EVIDENCE_DIR, filename)

@app.route('/')
def main_view():
    return '<body style="background:black;"><img src="/video_feed" style="width:100%;"></body>'

if __name__ == "__main__":
    tm = TrafficManager("yolov8n.pt")
    Thread(target=tm.process_loop, daemon=True).start()
    app.run(host='0.0.0.0', port=5001, threaded=True, use_reloader=False)