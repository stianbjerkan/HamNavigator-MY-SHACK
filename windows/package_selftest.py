"""Offline dependency check, without microphone capture or starting radio programs."""
import sys,json,pathlib,os
ROOT=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
def main():
    import tkinter, ssl, numpy, scipy, pyaudiowpatch, av, onnxruntime
    import PySide6
    from PySide6.QtWidgets import QApplication
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from faster_whisper import WhisperModel
    import callsign_audio,radio_assistant,desktop_host
    from package_support import prepare_bundle
    os.environ['HF_HUB_OFFLINE']='1'
    listener=callsign_audio.CallsignListener()
    status='optional, not installed'
    if listener.snapshot()['model_ready']:
        assert listener.load_model() is not None
        status='small loaded locally'
    for file in ['release/HamNavigator/HamNavigator.exe','release/HamNavigator-Map/HamNavigatorMap.exe','Radioassistent.exe']:
        assert (ROOT/file).is_file(),file
    print(json.dumps({'ok':True,'python':sys.version.split()[0],'qt':PySide6.__version__,'whisper':status,'microphone':'not opened'},ensure_ascii=False))
if __name__=='__main__':main()
