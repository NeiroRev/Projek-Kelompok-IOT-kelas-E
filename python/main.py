import csv
import os
import statistics
import cv2
import serial
import time
from datetime import datetime

from deteksi_wajah import MATA_KANAN, MATA_KIRI, buat_landmarker, deteksi, hitung_ear
from kelelahan import Kalibrator, PenilaiKelelahan, level_dari_skor, saran
from protokol import PembacaSerial, PengirimKritis, baris_telemetri

# --- KONFIGURASI SERIAL ---
# Sesuaikan dengan port ESP32 di Arduino IDE (Windows COMx, Linux/Mac /dev/ttyUSB0)
PORT_SERIAL = 'COM9'
BAUD_RATE = 115200

try:
    esp = serial.Serial(PORT_SERIAL, BAUD_RATE, timeout=1)
    time.sleep(2)
    print(f"Berhasil terhubung ke ESP32 di port {PORT_SERIAL}")
except Exception as e:
    esp = None
    print(f"Warning: Mode Uji Coba tanpa ESP32 (Port {PORT_SERIAL} tidak terdeteksi)")

# --- INISIALISASI MEDIAPIPE (Tasks API FaceLandmarker, 478 landmark) ---
MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'face_landmarker.task')
landmarker = buat_landmarker(MODEL)

# Threshold Laporan (ambang EAR kini dari kalibrasi otomatis, bawaan 0,25)
DURASI_BAHAYA = 2.0  # (Detik) Mata tertutup lebih dari 2 detik = Alarm
DURASI_AWAL = 1.0    # (Detik) Mata tertutup > 1 detik = Peringatan Kuning
DURASI_WAJAH_HILANG = 3.0  # (Detik) Wajah tidak terdeteksi >= N detik = Alarm (nilai awal, perlu disetel)
LOG_UJI = datetime.now().strftime('log_uji_%Y%m%d_%H%M%S.csv')  # Log unik per sesi (None = nonaktif)
waktu_mulai_tutup = None
waktu_mulai_hilang = None
waktu_infer_ms = []        # Waktu inferensi MediaPipe per frame (ms)
waktu_frame = []           # Waktu setiap frame diproses (untuk FPS efektif)
sinyal_frame = ''          # Karakter kritis yang dikirim pada frame ini (untuk log)

# --- FITUR SMART ---
kalibrator = Kalibrator()          # ambang EAR pribadi
penilai = PenilaiKelelahan()       # skor kelelahan prediktif
pembaca = PembacaSerial()          # perintah dashboard yang diteruskan ESP32
pengirim = PengirimKritis()        # karakter kritis dikirim saat berubah + ulang tiap 0,5 s
t_telemetri = 0.0
skor, level = -1, '-'

FONT = cv2.FONT_HERSHEY_SIMPLEX
WARNA_LEVEL = {'SEGAR': (0, 255, 0), 'WASPADA': (0, 255, 255), 'LELAH': (0, 140, 255), 'BAHAYA': (0, 0, 255), '-': (200, 200, 200)}


def kirim_kritis(karakter, t):
    global sinyal_frame
    sinyal_frame = karakter
    if esp and pengirim.perlu_kirim(karakter, t):
        esp.write(karakter.encode())


def ringkas(nama, data):
    if len(data) < 2:
        return
    data = sorted(data)
    p95 = data[int(0.95 * (len(data) - 1))]
    print(f"{nama}: rata-rata {statistics.mean(data):.1f}, median {statistics.median(data):.1f}, "
          f"p95 {p95:.1f} (n={len(data)})")


cap = cv2.VideoCapture(0)
if not cap.isOpened():
    print("[ERROR] Webcam tidak dapat dibuka.")
    raise SystemExit(1)
kalibrator.mulai(time.monotonic())

berkas_log = open(LOG_UJI, 'w', newline='') if LOG_UJI else None
log = csv.writer(berkas_log) if berkas_log else None
if log:
    log.writerow(['t', 'ear', 'ambang', 'wajah', 'sinyal'])

while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        kirim_kritis('1', time.monotonic())  # Kamera gagal: tidak bisa memantau, beri alarm (fail-safe)
        print("[ERROR] Frame kamera tidak terbaca. Alarm dinyalakan.")
        break

    t = time.monotonic()
    sinyal_frame = ''
    h, w, _ = frame.shape
    t_infer = time.perf_counter()
    wajah = deteksi(landmarker, frame, int(t * 1000))
    waktu_infer_ms.append((time.perf_counter() - t_infer) * 1000)
    waktu_frame.append(t)
    ambang = kalibrator.ambang  # selama kalibrasi ulang, ambang lama tetap dipakai
    rata_ear = None

    # 1. Jalur kritis: keputusan bahaya per frame (tidak berubah, hanya ambangnya pribadi)
    if wajah:
        waktu_mulai_hilang = None
        ear_kiri = hitung_ear(MATA_KIRI, wajah, w, h)
        ear_kanan = hitung_ear(MATA_KANAN, wajah, w, h)
        rata_ear = (ear_kiri + ear_kanan) / 2.0

        if rata_ear < ambang:
            if waktu_mulai_tutup is None:
                waktu_mulai_tutup = t
            else:
                durasi = t - waktu_mulai_tutup

                if durasi >= DURASI_BAHAYA:
                    cv2.putText(frame, "STATUS: BAHAYA MICRO-SLEEP", (20, 40), FONT, 0.8, (0, 0, 255), 2)
                    kirim_kritis('1', t)  # Trigger alarm

                elif durasi >= DURASI_AWAL:
                    cv2.putText(frame, "STATUS: Peringatan Dini", (20, 40), FONT, 0.8, (0, 255, 255), 2)
                    kirim_kritis('W', t)  # Trigger LED Kuning
        else:
            waktu_mulai_tutup = None
            cv2.putText(frame, "STATUS: FOKUS", (20, 40), FONT, 0.8, (0, 255, 0), 2)
            kirim_kritis('0', t)  # Reset sinyal peringatan

        cv2.putText(frame, f"Nilai EAR: {rata_ear:.2f}", (20, 80), FONT, 0.6, (255, 255, 255), 1)
    else:
        # Wajah hilang (menunduk/keluar frame). Kepala jatuh saat microsleep sering membuat wajah
        # tak terdeteksi, jadi kondisi ini TIDAK boleh diam: >= 1 detik peringatan, >= N detik alarm.
        waktu_mulai_tutup = None
        if waktu_mulai_hilang is None:
            waktu_mulai_hilang = t
        hilang = t - waktu_mulai_hilang

        if hilang >= DURASI_WAJAH_HILANG:
            cv2.putText(frame, "ALARM: WAJAH TIDAK TERDETEKSI", (20, 40), FONT, 0.8, (0, 0, 255), 2)
            kirim_kritis('1', t)  # Trigger alarm
        elif hilang >= DURASI_AWAL:
            cv2.putText(frame, "WAJAH TIDAK TERDETEKSI", (20, 40), FONT, 0.8, (0, 165, 255), 2)
            kirim_kritis('W', t)  # LED kuning
        else:
            cv2.putText(frame, "WAJAH TIDAK TERDETEKSI", (20, 40), FONT, 0.8, (0, 165, 255), 2)
            kirim_kritis('0', t)  # hilang < 1 detik: lepas 'W' sebelumnya agar LED kuning tidak tersangkut

    if log:
        log.writerow([f"{t:.3f}", '' if rata_ear is None else f"{rata_ear:.4f}", f"{ambang:.4f}",
                      int(bool(wajah)), sinyal_frame])

    # 2. Fitur smart (jalur non-kritis, setelah karakter kritis frame ini terkirim)
    kalibrator.tambah(t, rata_ear)
    penilai.tambah(t, rata_ear, ambang)

    if esp and esp.in_waiting:
        for perintah in pembaca.masukkan(esp.read(esp.in_waiting)):
            if perintah == 'KALIBRASI':
                kalibrator.mulai(t)  # diabaikan bila kalibrasi sedang berjalan

    if t - t_telemetri >= 1.0:
        t_telemetri = t
        skor = penilai.skor(t, kalibrator.baseline is not None)
        level = level_dari_skor(skor)
        if esp:
            esp.write(baris_telemetri(rata_ear, ambang, kalibrator.baseline, penilai.perclos60(t), skor, level,
                                      kalibrator.status))

    baseline = f"{kalibrator.baseline:.3f}" if kalibrator.baseline is not None else "-"
    cv2.putText(frame, f"Ambang pribadi: {ambang:.3f} (baseline {baseline})", (20, 110), FONT, 0.6, (255, 255, 255), 1)
    cv2.putText(frame, f"Skor kelelahan: {skor if skor >= 0 else '-'}  {level}", (20, 140), FONT, 0.7, WARNA_LEVEL[level], 2)
    cv2.putText(frame, saran(level), (20, 170), FONT, 0.6, WARNA_LEVEL[level], 1)
    if kalibrator.berjalan:
        cv2.putText(frame, "KALIBRASI: tatap kamera dengan mata terbuka normal", (20, h - 20), FONT, 0.6, (255, 255, 0), 2)
    elif kalibrator.status == 2:
        cv2.putText(frame, "Kalibrasi gagal (wajah sering hilang). Tekan 'c' untuk ulang", (20, h - 20), FONT, 0.6, (0, 0, 255), 2)

    cv2.imshow("Monitor Edge (Kelompok 8)", frame)
    tombol = cv2.waitKey(1) & 0xFF
    if tombol == ord('q'):
        break
    if tombol == ord('c'):
        kalibrator.mulai(t)

cap.release()
cv2.destroyAllWindows()
if esp:
    esp.write(b'0')  # bersihkan LED kuning bila program ditutup
    esp.close()
if berkas_log:
    berkas_log.close()

# Ringkasan kinerja untuk Tabel 13 (diukur di laptop yang dipakai)
ringkas("Inferensi MediaPipe (ms/frame)", waktu_infer_ms)
if len(waktu_frame) > 1:
    print(f"FPS efektif (inferensi + tampilan): {(len(waktu_frame) - 1) / (waktu_frame[-1] - waktu_frame[0]):.1f}")