FROM python:3.12-slim

# opencv-python-headless = OpenCV without GUI deps (no libGL etc.) — keeps the
# image small and avoids dragging in X11/Qt that we'd never use.
# numpy is a transitive dep of cv2; pinning here for clarity.
RUN pip install --no-cache-dir \
    opencv-python-headless==4.10.0.84 \
    numpy==2.1.3

COPY indexer.py /app/indexer.py
WORKDIR /app

CMD ["python", "-u", "indexer.py"]
