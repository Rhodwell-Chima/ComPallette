FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ARG COMPALLETTE_BUILD_REVISION=development
ENV COMPALLETTE_BUILD_REVISION=${COMPALLETTE_BUILD_REVISION}

WORKDIR /app

COPY requirements.txt requirements.lock /app/
RUN pip install --no-cache-dir -r requirements.txt && pip check
RUN groupadd --gid 10001 compallette && useradd --uid 10001 --gid 10001 --no-create-home compallette

COPY --chown=10001:10001 . /app/
# Public static assets only; this build-only value is never a runtime credential.
RUN DEBUG=1 COMPALLETTE_ALLOW_SQLITE=1 SECRET_KEY=build-only-static-assets-not-a-runtime-credential \
    python manage.py collectstatic --noinput \
    && chown -R 10001:10001 /app/staticfiles
USER 10001:10001

EXPOSE 8000

# Schema changes are a controlled release operation, never a web startup side effect.
CMD ["gunicorn", "compallette.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "30", "--forwarded-allow-ips", ""]
