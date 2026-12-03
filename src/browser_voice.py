"""Short browser WAV uploads, processed in memory using existing Google speech recognition."""
import io
import threading
import wave
import speech_recognition as sr

MAX_BYTES = 1_000_000
gate = threading.BoundedSemaphore(1)


def transcribe(payload, language):
    if language not in ('de-DE', 'en-US'):
        raise ValueError('Choose German or English.')
    if len(payload) > MAX_BYTES:
        raise ValueError('Recording is too large. Maximum length is 30 seconds.')
    try:
        with wave.open(io.BytesIO(payload), 'rb') as audio:
            count = audio.getnframes()
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000) or not 1600 <= count <= 480000:
                raise ValueError('Use a recording between 0.1 and 30 seconds.')
            frames = audio.readframes(count)
            if len(frames) != count * 2:
                raise ValueError('Incomplete recording. Please try again.')
    except (wave.Error, EOFError) as error:
        raise ValueError('Invalid recording. Please try again.') from error
    recognizer = sr.Recognizer()
    recognizer.operation_timeout = 15
    text = recognizer.recognize_google(sr.AudioData(frames, 16000, 2), language=language)
    return text.strip()[:2000]
