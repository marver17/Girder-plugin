# Basato sull'esempio ufficiale trame-slicer (docker/Dockerfile del repo KitwareMedical).
# Un'unica immagine per i due backend di rendering; si sceglie a runtime con
# VTK_DEFAULT_OPENGL_WINDOW:
#   GPU NVIDIA : docker run --runtime=nvidia -e VTK_DEFAULT_OPENGL_WINDOW=vtkEGLRenderWindow ...
#   CPU        : docker run -e VTK_DEFAULT_OPENGL_WINDOW=vtkOSOpenGLRenderWindow ...
# Contesto di build: la cartella trame-app/ (docker build -f docker/Dockerfile .)
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1
WORKDIR /app

# NB: l'esempio ufficiale installa libjpeg-turbo-official, pacchetto di un repo esterno non
# presente in ubuntu:24.04 (apt non lo trova): qui libturbojpeg dal repo Ubuntu.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libturbojpeg libgl1-mesa-dri mesa-utils libegl1 libgles2 libosmesa6-dev \
        python3-pip python3.12-venv \
    && rm -rf /var/lib/apt/lists/*

# Il driver NVIDIA viene montato dal runtime nvidia (serve la capability graphics per EGL)
ENV NVIDIA_DRIVER_CAPABILITIES=all NVIDIA_VISIBLE_DEVICES=all

RUN python3 -m venv /app/venv
ENV PATH="/app/venv/bin:$PATH"

# Prima le dipendenze (layer in cache), poi il codice
COPY pyproject.toml /app/pyproject.toml
RUN mkdir -p src/diadema_trame && touch src/diadema_trame/__init__.py \
    && pip install --no-cache-dir ".[dev]"
COPY src /app/src
RUN pip install --no-cache-dir --no-deps --force-reinstall .
COPY scripts /app/scripts

EXPOSE 8080
ENTRYPOINT ["python3", "-m", "diadema_trame.main", "--host", "0.0.0.0", "--port", "8080"]
