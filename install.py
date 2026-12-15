"""Provision only the project's private virtual environment."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
PY = ROOT/'.venv/Scripts/python.exe'


def install(gpu):
    os.chdir(ROOT)
    if not PY.exists():
        print('创建项目独立 Python 环境…', flush=True)
        subprocess.check_call([sys.executable, '-m', 'venv', '.venv'])
    env = dict(os.environ, PYTHONUTF8='1', PIP_DISABLE_PIP_VERSION_CHECK='1',
               PIP_NO_INPUT='1', PIP_PROGRESS_BAR='off')
    cmd = [str(PY), '-m', 'pip', 'install', '--upgrade', '--timeout', '100',
           '--only-binary=:all:',
           '--retries', '1', '-r', 'gpu.txt' if gpu else 'requirements.txt']
    code = subprocess.call(cmd, env=env)
    if code:
        print('正在重试 PyPI 官方源…', flush=True)
        code = subprocess.call(cmd + ['--index-url', 'https://pypi.org/simple'], env=env)
    if code:
        return code
    test = ('import nvidia.cublas, nvidia.cudnn' if gpu else
            'import yt_dlp, faster_whisper, imageio_ffmpeg, numpy, onnxruntime, sentencepiece; print(imageio_ffmpeg.get_ffmpeg_exe())')
    return subprocess.call([str(PY), '-c', test], env=env)


if __name__ == '__main__':
    if '--douyin' in sys.argv:
        env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(ROOT/'.venv/pw'),
                   PIP_DISABLE_PIP_VERSION_CHECK='1', PIP_NO_INPUT='1', PYTHONUTF8='1')
        print('正在安装抖音公开播放页组件…', flush=True)
        subprocess.check_call([str(PY), '-m', 'pip', 'install', '--only-binary=:all:',
                               '--upgrade', 'playwright>=1.51,<2'], env=env)
        sys.exit(subprocess.call([str(PY), '-m', 'playwright', 'install', 'chromium',
                                  '--only-shell', '--no-progress'], env=env))
    if '--model' in sys.argv:
        from worker import get_model
        size = sys.argv[sys.argv.index('--model')+1]
        if size not in ('tiny','base','small','medium'):
            raise ValueError('Unknown model')
        print(f'正在下载并验证 {size} 模型，首次加载需要几分钟…', flush=True)
        model, _, _ = get_model(size, True, notify=False)
        sys.exit(0)
    sys.exit(install('--gpu' in sys.argv))

