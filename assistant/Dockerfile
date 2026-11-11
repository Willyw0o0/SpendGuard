# LLM assistant API. Built from the assistant/ folder.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY gunicorn.conf.py ./
COPY spendguard_assistant ./spendguard_assistant
COPY eval ./eval
COPY recordings ./recordings

RUN useradd --create-home app
USER app

EXPOSE 8200
CMD ["gunicorn", "--config", "gunicorn.conf.py", "spendguard_assistant.server:create_app()"]
