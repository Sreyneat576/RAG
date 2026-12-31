FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY web.py .
CMD ["streamlit", "run", "web.py", "--server.address=0.0.0.0", "--server.port=8501", "--browser.gatherUsageStats=false", "--browser.serverAddress=localhost", "--client.toolbarMode=minimal"]
