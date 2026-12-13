name: Build APK

on:
  push:
  workflow_dispatch:

jobs:
  build:
    runs-on: ubuntu-22.04
    steps:
      - name: Baixar o código
        uses: actions/checkout@v4

      - name: Instalar dependências
        run: |
          sudo apt-get update
          sudo apt-get install -y build-essential git zip unzip openjdk-17-jdk
          pip3 install --user buildozer cython
          echo "$HOME/.local/bin" >> $GITHUB_PATH

      - name: Baixar o SDK (primeira etapa)
        run: echo y | buildozer -v android debug || true

      - name: Preparar build-tools
        run: |
          SDK="$HOME/.buildozer/android/platform/android-sdk"
          yes | "$SDK/tools/bin/sdkmanager" --sdk_root="$SDK" "build-tools;33.0.2" || true
          mkdir -p "$SDK/build-tools"
          ln -sfn "$SDK/build-tools/33.0.2" "$SDK/build-tools/38.0.0rc1"
          ls "$SDK/build-tools"

      - name: Compilar o APK
        run: echo y | buildozer -v android debug

      - name: Guardar o APK
        uses: actions/upload-artifact@v4
        with:
          name: pixel-knight-arena-apk
          path: bin/*.apk
