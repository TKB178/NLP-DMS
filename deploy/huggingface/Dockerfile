# Hugging Face Docker Space for the Streamlit receipt DMS (app.py).
# Built from the folder deploy/huggingface/stage.py assembles; see deploy/huggingface/README.md.
FROM python:3.12-slim

# Tesseract is the OCR engine the app prefers (EasyOCR is ~40x slower on CPU).
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr \
 && rm -rf /var/lib/apt/lists/*

# Spaces run the container as user 1000.
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    DMS_OCR=tesseract
WORKDIR /home/user/app

# CPU-only torch first, so requirements.txt does not pull the multi-GB CUDA build.
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user torch==2.4.0 torchvision==0.19.0 \
        --index-url https://download.pytorch.org/whl/cpu \
 && pip install --no-cache-dir --user -r requirements.txt \
 && python -m spacy download en_core_web_sm

COPY --chown=user . .

# Ingest the sample receipts at build time: the Space opens with documents to search,
# the spaCy / sentence-transformer models are already downloaded, and a broken OCR
# setup fails the build instead of the first visitor's click.
RUN python -m dms.cli ingest data/samples

EXPOSE 7860
# XSRF and CORS off: Streamlit's file upload returns 403 inside the Spaces iframe otherwise.
CMD ["python", "-m", "streamlit", "run", "app.py", \
     "--server.port", "7860", "--server.address", "0.0.0.0", "--server.headless", "true", \
     "--server.enableXsrfProtection", "false", "--server.enableCORS", "false"]
