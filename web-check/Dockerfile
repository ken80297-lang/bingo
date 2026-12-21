FROM mcr.microsoft.com/playwright/python:v1.55.0-noble
RUN pip install --no-cache-dir playwright==1.55.0
WORKDIR /app
COPY probe.py .
RUN python -m py_compile probe.py && node -v
USER pwuser
CMD ["python","-u","probe.py"]
