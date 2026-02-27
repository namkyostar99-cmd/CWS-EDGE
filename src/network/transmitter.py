import requests


class DataTransmitter:
    def __init__(self, server_url):
        # [수정] /api/v1/update → /api/sync/violations (CWS-Server 실제 엔드포인트)
        self.api_url = f"{server_url}/api/sync/violations"

    def send_violation(self, obj_id, timestamp, fname):
        """
        CWS-Server의 /api/sync/violations 엔드포인트 규격에 맞춰 전송.
        Server는 list 형태를 기대하므로 배열로 감싸서 전송.
        """
        payload = [{
            "title": "신호위반 감지",
            "plate_number": f"ID-{obj_id}",
            "timestamp": timestamp,
            "location": "Pyeongtaek Main St.",
            "evidence_url": fname
        }]
        try:
            resp = requests.post(self.api_url, json=payload, timeout=3)
            if resp.status_code == 200:
                print(f"✅ 중앙 서버 동기화 성공: {fname}")
                return True
            else:
                print(f"⚠️ 중앙 서버 응답 오류: {resp.status_code}")
                return False
        except Exception as e:
            print(f"❌ 전송 실패: {e}")
            return False