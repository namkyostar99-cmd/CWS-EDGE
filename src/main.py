import cv2
import numpy as np
import os
import json
import requests
from datetime import datetime
from threading import Thread, Lock
from flask import Flask, Response, request, jsonify, render_template_string, send_from_directory
from ultralytics import YOLO
import database as db  # database.py 모듈

# [설정] 중앙 서버 주소
CENTRAL_SERVER_URL = "http://127.0.0.1:5000" # 실제 서버 IP로 변경 가능

# DB 초기화
db.init_db()

class TrafficManager:
    def __init__(self, stream_url):
        try:
            self.model = YOLO('best.pt') 
        except:
            self.model = YOLO('yolov8n.pt')

        self.stream_url = stream_url
        self.roi_points = [] 
        self.violated_ids = set()
        self.current_signal = "RED"
        self.save_folder = "resources/evidence/"
        self.fix_w, self.fix_h = 1280, 720 
        self.latest_logs = []

        if not os.path.exists(self.save_folder):
            os.makedirs(self.save_folder)

        # DB에서 기존 ROI 로드
        saved_roi = db.get_roi_db(self.stream_url)
        if saved_roi:
            pts = json.loads(saved_roi)
            self.roi_points = np.array([[int(p['px'] * 1.6), int(p['py'] * 1.6)] for p in pts], dtype=np.int32)

    def set_roi(self, points):
        db.save_roi_db(self.stream_url, json.dumps(points))
        self.roi_points = np.array([[int(p['px'] * 1.6), int(p['py'] * 1.6)] for p in points], dtype=np.int32)
        self.violated_ids.clear()

    def send_to_central_server(self, violation_data):
        """중앙 서버의 /api/sync/violations 엔드포인트로 데이터 전송"""
        try:
            payload = [{
                "title": "신호위반 감지",
                "plate_number": f"ID-{violation_data['obj_id']}",
                "timestamp": violation_data['time_full'],
                "location": "Pyeongtaek Main St.",
                "evidence_url": violation_data['fname']
            }]
            resp = requests.post(f"{CENTRAL_SERVER_URL}/api/sync/violations", json=payload, timeout=3)
            if resp.status_code == 200:
                print(f"✅ 중앙 서버 동기화 성공: {violation_data['fname']}")
        except Exception as e:
            print(f"❌ 중앙 서버 통신 실패: {e}")

    def draw_and_analyze(self, frame):
        frame = cv2.resize(frame, (self.fix_w, self.fix_h))
        results = self.model.track(frame, imgsz=640, conf=0.22, persist=True, verbose=False)
        
        current_ids = []
        if results[0].boxes.id is not None:
            boxes = results[0].boxes.xyxy.cpu().numpy().astype(int)
            ids = results[0].boxes.id.cpu().numpy().astype(int)
            clss = results[0].boxes.cls.cpu().numpy().astype(int)
            names = self.model.names
            current_ids = [int(i) for i in ids.tolist()]

            # 신호등 상태 파악
            for box, cls in zip(boxes, clss):
                if names[cls] == 'traffic_light':
                    self.current_signal = self.detect_signal_color(frame, box)

            # 위반 분석
            for box, tid, cls in zip(boxes, ids, clss):
                if names[cls] in ['car', 'truck', 'bus', 'motorcycle']:
                    cx, cy = (box[0] + box[2]) // 2, box[3]
                    is_inside = cv2.pointPolygonTest(self.roi_points, (float(cx), float(cy)), False) >= 0 if len(self.roi_points) >= 3 else False
                    
                    safe_tid = int(tid)
                    if self.current_signal == "RED" and is_inside and safe_tid not in self.violated_ids:
                        self.violated_ids.add(safe_tid)
                        now = datetime.now()
                        fname = f"v_{safe_tid}_{now.strftime('%H%M%S')}.jpg"
                        
                        # 1. 캡처 및 로컬 저장
                        snap = frame.copy()
                        cv2.rectangle(snap, (box[0], box[1]), (box[2], box[3]), (0, 0, 255), 3)
                        cv2.imwrite(os.path.join(self.save_folder, fname), snap)

                        # 2. 로컬 DB 저장
                        db_id = db.add_violation_db(safe_tid, fname, self.stream_url)

                        # 3. 중앙 서버 전송 (별도 스레드)
                        v_info = {
                            "obj_id": safe_tid,
                            "time_full": now.strftime('%Y-%m-%d %H:%M:%S'),
                            "fname": fname
                        }
                        Thread(target=self.send_to_central_server, args=(v_info,), daemon=True).start()

                        # 4. 엣지 UI 로그 업데이트
                        self.latest_logs.insert(0, {"db_id": int(db_id), "time": now.strftime('%H:%M:%S'), "obj_id": safe_tid, "fname": fname})
                        if len(self.latest_logs) > 10: self.latest_logs.pop()

                    color = (0, 0, 255) if safe_tid in self.violated_ids else (0, 255, 0)
                    cv2.rectangle(frame, (box[0], box[1]), (box[2], box[3]), color, 2)
                    cv2.putText(frame, f"ID:{safe_tid}", (box[0], box[1]-5), 0, 0.5, color, 2)

        self.violated_ids = {tid for tid in self.violated_ids if tid in current_ids}
        if len(self.roi_points) >= 3:
            cv2.polylines(frame, [self.roi_points], True, (0, 255, 255), 2)
        return frame

    def detect_signal_color(self, frame, box):
        x1, y1, x2, y2 = map(int, box)
        light_img = frame[max(0, y1):y2, max(0, x1):x2]
        if light_img.size == 0: return self.current_signal
        hsv = cv2.cvtColor(light_img, cv2.COLOR_BGR2HSV)
        r_mask = cv2.inRange(hsv, (0, 100, 100), (10, 255, 255)) + cv2.inRange(hsv, (160, 100, 100), (180, 255, 255))
        g_mask = cv2.inRange(hsv, (40, 100, 100), (90, 255, 255))
        return "RED" if cv2.countNonZero(r_mask) > cv2.countNonZero(g_mask) else "GREEN"

# --- [Flask 서버 구성] ---
app = Flask(__name__)
STREAM_URL = "http://210.99.70.120:1935/live/cctv006.stream/playlist.m3u8"
manager = TrafficManager(STREAM_URL)
output_frame = None
lock = Lock()

HTML_PAGE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>CWS-EDGE Dashboard</title>
    <style>
        :root { --bg: #0f0f12; --card: #1c1c21; --accent: #3d5afe; --text: #e0e0e0; }
        body { background: var(--bg); color: var(--text); font-family: sans-serif; display: flex; justify-content: center; padding: 20px; margin: 0; }
        .dashboard { display: grid; grid-template-columns: 800px 380px; gap: 20px; max-width: 1200px; }
        .video-section { background: var(--card); border-radius: 12px; overflow: hidden; box-shadow: 0 10px 30px rgba(0,0,0,0.5); }
        .video-wrapper { position: relative; width: 800px; height: 450px; background: #000; }
        #roiCanvas { position: absolute; top: 0; left: 0; cursor: crosshair; }
        .card { background: var(--card); border-radius: 12px; padding: 15px; box-shadow: 0 4px 15px rgba(0,0,0,0.3); }
        .signal-badge { font-size: 24px; font-weight: bold; text-align: center; padding: 12px; border-radius: 8px; border: 2px solid; }
        .RED { color: #ff3d00; border-color: #ff3d00; background: rgba(255, 61, 0, 0.1); }
        .GREEN { color: #00e676; border-color: #00e676; background: rgba(0, 230, 118, 0.1); }
        .log-list { height: 320px; overflow-y: auto; margin-top: 10px; }
        .log-entry { background: #25252b; padding: 10px; margin-bottom: 8px; border-radius: 6px; display: flex; justify-content: space-between; align-items: center; border-left: 3px solid var(--accent); font-size: 13px; }
        .btn-view { background: var(--accent); color: white; border: none; padding: 5px 10px; border-radius: 4px; cursor: pointer; text-decoration: none; font-size: 11px; }
    </style>
</head>
<body>
<div class="dashboard">
    <div class="video-section">
        <div class="video-wrapper">
            <img src="/video_feed">
            <canvas id="roiCanvas" width="800" height="450"></canvas>
        </div>
        <div style="padding:15px; display:flex; gap:10px;">
            <button onclick="saveROI()" style="background:var(--accent); color:white; border:none; padding:10px 20px; border-radius:6px; cursor:pointer; font-weight:bold;">📍 ROI 구역 확정 저장</button>
            <button onclick="resetCanvas()" style="background:transparent; color:#888; border:1px solid #444; padding:10px 20px; border-radius:6px; cursor:pointer;">초기화</button>
        </div>
    </div>
    <div class="side-panel" style="display:flex; flex-direction:column; gap:20px;">
        <div class="card">
            <div id="signal-badge" class="signal-badge RED">RED</div>
            <div style="font-size:11px; color:#555; word-break:break-all; margin-top:10px;">Edge Target: {{ central_url }}</div>
        </div>
        <div class="card">
            <strong>Edge Real-time Logs</strong>
            <div id="logs" class="log-list">대기 중...</div>
        </div>
    </div>
</div>
<script>
    const canvas = document.getElementById('roiCanvas');
    const ctx = canvas.getContext('2d');
    let pts = [];
    canvas.onclick = (e) => {
        const r = canvas.getBoundingClientRect();
        pts.push({px: e.clientX - r.left, py: e.clientY - r.top});
        if(pts.length > 4) pts.shift();
        draw();
    };
    function resetCanvas() { pts = []; ctx.clearRect(0,0,800,450); }
    function draw() {
        ctx.clearRect(0,0,800,450);
        if(pts.length === 0) return;
        ctx.strokeStyle = "#3d5afe"; ctx.lineWidth = 3; ctx.beginPath();
        pts.forEach((p, i) => i==0 ? ctx.moveTo(p.px,p.py) : ctx.lineTo(p.px,p.py));
        if(pts.length === 4) { ctx.closePath(); ctx.fillStyle = "rgba(61, 90, 254, 0.2)"; ctx.fill(); }
        ctx.stroke();
    }
    function saveROI() {
        if(pts.length < 4) { alert("4개의 점을 찍어주세요."); return; }
        fetch('/api/set_roi', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({points:pts})})
        .then(() => alert("엣지 및 DB 저장 완료"));
    }
    setInterval(() => {
        fetch('/api/status').then(r => r.json()).then(data => {
            const sb = document.getElementById('signal-badge');
            sb.innerText = data.signal; sb.className = "signal-badge " + data.signal;
            document.getElementById('logs').innerHTML = data.logs.map(l => `
                <div class="log-entry">
                    <span>[${l.time}] ID: ${l.obj_id}</span>
                    <a href="/evidence/${l.fname}" target="_blank" class="btn-view">보기</a>
                </div>
            `).join('');
        });
    }, 1000);
</script>
</body>
</html>
"""

@app.route('/')
def index(): return render_template_string(HTML_PAGE, central_url=CENTRAL_SERVER_URL)

@app.route('/api/status')
def get_status(): return jsonify({"signal": manager.current_signal, "logs": manager.latest_logs})

@app.route('/api/set_roi', methods=['POST'])
def set_roi():
    manager.set_roi(request.json['points'])
    return jsonify({"status": "ok"})

# [중요] 중앙 서버가 이미지를 요청할 때 응답하는 엔드포인트
@app.route('/api/get_evidence_file/<filename>')
def get_evidence_file(filename):
    return send_from_directory(os.path.abspath("resources/evidence"), filename)

# 엣지 UI에서 직접 보기용
@app.route('/evidence/<filename>')
def view_local_evidence(filename):
    return send_from_directory(os.path.abspath("resources/evidence"), filename)

@app.route('/video_feed')
def video_feed():
    def gen():
        while True:
            with lock:
                if output_frame is None: continue
                display_img = cv2.resize(output_frame, (800, 450))
                _, buf = cv2.imencode('.jpg', display_img)
            yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + buf.tobytes() + b'\r\n')
    return Response(gen(), mimetype='multipart/x-mixed-replace; boundary=frame')

def process_loop():
    global output_frame
    cap = cv2.VideoCapture(STREAM_URL)
    while cap.isOpened():
        ret, frame = cap.read()
        if not ret: break
        processed = manager.draw_and_analyze(frame)
        with lock: output_frame = processed.copy()

if __name__ == "__main__":
    Thread(target=process_loop, daemon=True).start()
    app.run(host='0.0.0.0', port=5001)