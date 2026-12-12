FROM ubuntu:22.04

RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates curl mosquitto python3 python3-pip python3-tk binutils xvfb xauth \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m pip install --no-cache-dir PyInstaller==6.22.3 pyserial==3.5
RUN mkdir -p /opt/espressif /opt/littlefs \
    && curl -fLSs -o /tmp/esptool.tar.gz https://github.com/espressif/esptool/releases/download/v5.3.1/esptool-v5.3.1-linux-amd64.tar.gz \
    && echo 'e9cc641f8e4a0b644b52836d7a6b59f3c6d3261213c5ccc41f8f3c3035d06aa4  /tmp/esptool.tar.gz' | sha256sum -c \
    && tar -xf /tmp/esptool.tar.gz -C /opt/espressif --strip-components=1 \
    && curl -fLSs -o /tmp/mklittlefs.tar.gz https://github.com/earlephilhower/mklittlefs/releases/download/4.0.2/x86_64-linux-gnu-mklittlefs-db0513a.tar.gz \
    && echo '7a70428b7089bf1c9d481b0e070e99cd8a430d37e197b7d3db64f24ba8891508  /tmp/mklittlefs.tar.gz' | sha256sum -c \
    && tar -xf /tmp/mklittlefs.tar.gz -C /opt/littlefs --strip-components=1 \
    && rm /tmp/esptool.tar.gz /tmp/mklittlefs.tar.gz
RUN apt-get update && apt-get install -y --no-install-recommends libpython3.10 \
    && rm -rf /var/lib/apt/lists/*
