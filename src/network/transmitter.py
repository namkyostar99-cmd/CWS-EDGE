import requests

class DataTransmitter:
    def __init__(self, server_url):
        self.api_url = f"{server_url}/api/v1/update"

    def send_url_only(self, tid, ts, v_url):
        # 이미지는 보내지 않고 URL만 JSON에 담아 전송
        payload = {
            "track_id": tid,
            "timestamp": ts,
            "url": v_url
        }
        try:
            requests.post(self.api_url, json=payload, timeout=2)
        except Exception as e:
            print(f"URL 전송 실패: {e}")