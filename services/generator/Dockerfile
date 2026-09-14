FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY spendguard_generator ./spendguard_generator

# Run as a non-root user.
RUN useradd --create-home app
USER app

ENTRYPOINT ["python", "-m", "spendguard_generator"]
CMD ["--help"]
