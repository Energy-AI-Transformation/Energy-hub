FROM python:3.12-slim
# load_all.py 체인은 psycopg2 + polars 만 사용 (landcover/jeju 스크립트는 수동 실행용)
RUN pip install --no-cache-dir psycopg2-binary polars
COPY . /etl
CMD ["python", "/etl/load_all.py"]
