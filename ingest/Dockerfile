FROM python:3.12-slim
WORKDIR /srv

# System libraries needed to open images
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*

# CPU version of PyTorch first, so that Docling does not install the large GPU version.
RUN pip install --no-cache-dir torch==2.16.0 torchvision --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Models are saved inside the image, so reading files works without the internet.
# The text-reading (OCR) model uses the ONNX format: PyTorch refuses the old format of the other version.
RUN docling-tools models download -q -o /models/docling layout tableformer && rm -rf /root/.cache
RUN docling-tools models download -q -o /models/docling rapidocr --rapidocr-backend-lang onnxruntime:en && rm -rf /root/.cache
RUN hf download BAAI/bge-m3 tokenizer.json tokenizer_config.json special_tokens_map.json sentencepiece.bpe.model config.json --local-dir /models/bge-m3-tokenizer && rm -rf /root/.cache
ENV DOCLING_ARTIFACTS_PATH=/models/docling TOKENIZER_PATH=/models/bge-m3-tokenizer HF_HUB_OFFLINE=1

COPY *.py ./
CMD ["python", "worker.py"]
