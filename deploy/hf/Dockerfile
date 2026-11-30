# 허깅페이스 Spaces(Docker)용 이미지. 코드는 이 저장소에서, 데이터(DB와 카드)는 시작할 때 비공개 데이터셋에서 받는다.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY deploy/requirements.txt /app/requirements.txt
RUN pip install -r /app/requirements.txt

COPY backend/app /app/backend/app
COPY frontend /app/frontend
COPY deploy/hf/start.py /app/start.py

# Spaces는 보통 UID 1000 사용자로 실행한다. 데이터 폴더를 쓸 수 있게 만든다.
RUN useradd -m -u 1000 user && mkdir -p /app/backend/data/cards /app/backend/data/logs && chown -R user /app
USER user

ENV TRUST_FORWARDED_FOR=on PORT=7860
EXPOSE 7860
CMD ["python", "/app/start.py"]
