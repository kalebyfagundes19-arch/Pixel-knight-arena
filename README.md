# Pixel Knight Arena - APK para Android

O `main.py` é o próprio jogo. O `buildozer.spec` define o nome, as permissões
de rede (para o modo online) e a orientação (paisagem).

## Opção 1: GitHub Actions (sem instalar nada no computador)

1. Crie um repositório novo no GitHub (pode ser privado).
2. Envie para ele todos os arquivos desta pasta, incluindo a pasta `.github`.
3. Abra a aba **Actions** do repositório, escolha **Build APK** e clique em
   **Run workflow**.
4. Espere terminar (a primeira vez leva de 30 a 60 minutos).
5. Abra a execução concluída, role até **Artifacts** e baixe
   `pixel-knight-arena-apk`. Dentro dele está o APK.
6. Copie o APK para o celular e instale (é preciso permitir instalação de
   fontes desconhecidas).

## Opção 2: compilar no seu computador (Linux ou WSL Ubuntu)

```
sudo apt update
sudo apt install -y python3-pip build-essential git zip unzip openjdk-17-jdk
pip3 install --user buildozer cython
cd pixel-knight-arena
buildozer -v android debug
```

O APK sai em `bin/pixelknightarena-1.0-debug.apk`.

## Modo online

Para jogar pela internet, o servidor de salas precisa estar ligado em um PC
ou VPS com a porta TCP aberta:

```
python3 main.py servidor 7800
```

Depois, coloque o endereço desse servidor em `RELAY_ADDR` (perto da linha
2918 do `main.py`). Sem isso, a opção INTERNET não encontra salas.
