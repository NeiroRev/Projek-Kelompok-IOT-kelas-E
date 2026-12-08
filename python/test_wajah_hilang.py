"""Tes unit skenario wajah hilang dan kamera gagal pada jalur kritis (5 skenario)."""
import unittest
from protokol import PengirimKritis

DURASI_AWAL = 1.0
DURASI_BAHAYA = 2.0
DURASI_WAJAH_HILANG = 3.0


def simulasi_jalur_kritis(urutan_frame, ambang=0.25, fps=30):
    """Menjalankan logika jalur kritis main.py pada data sintetis dengan jam 30 fps.
    urutan_frame: list of (ret, ear) — ret=False untuk kamera gagal, ear=None untuk wajah hilang.
    Mengembalikan list tuple (t, karakter) setiap kali karakter dikirim ke serial stub.
    """
    pengirim = PengirimKritis()
    waktu_mulai_tutup = None
    waktu_mulai_hilang = None
    terkirim = []

    def kirim(karakter, t):
        if pengirim.perlu_kirim(karakter, t):
            terkirim.append((round(t, 3), karakter))

    for idx, (ret, ear) in enumerate(urutan_frame):
        t = idx / fps
        if not ret:
            kirim('1', t)
            break
        if ear is not None:
            waktu_mulai_hilang = None
            if ear < ambang:
                if waktu_mulai_tutup is None:
                    waktu_mulai_tutup = t
                else:
                    durasi = t - waktu_mulai_tutup
                    if durasi >= DURASI_BAHAYA:
                        kirim('1', t)
                    elif durasi >= DURASI_AWAL:
                        kirim('W', t)
            else:
                waktu_mulai_tutup = None
                kirim('0', t)
        else:
            waktu_mulai_tutup = None
            if waktu_mulai_hilang is None:
                waktu_mulai_hilang = t
            hilang = t - waktu_mulai_hilang
            if hilang >= DURASI_WAJAH_HILANG:
                kirim('1', t)
            elif hilang >= DURASI_AWAL:
                kirim('W', t)
            else:
                kirim('0', t)
    return terkirim


class TestWajahHilang(unittest.TestCase):
    def test_wajah_hilang_setengah_detik_tanpa_peringatan(self):
        # 15 frame (0,5 s) wajah hilang tidak boleh memicu 'W' maupun '1'
        frames = [(True, None)] * 15
        karakter = [k for _, k in simulasi_jalur_kritis(frames)]
        self.assertNotIn('W', karakter)
        self.assertNotIn('1', karakter)

    def test_wajah_hilang_empat_detik_picu_w_dan_1(self):
        # 125 frame (>4 s) wajah hilang: 'W' di >=1 s, '1' di >=3 s
        frames = [(True, None)] * 125
        hasil = simulasi_jalur_kritis(frames)
        t_w = next(t for t, k in hasil if k == 'W')
        t_1 = next(t for t, k in hasil if k == '1')
        self.assertGreaterEqual(t_w, 1.0)
        self.assertLess(t_w, 1.1)
        self.assertGreaterEqual(t_1, 3.0)
        self.assertLess(t_1, 3.1)

    def test_led_kuning_tidak_tersangkut_saat_tutup_lalu_wajah_hilang(self):
        # Mata tertutup 1,2 s ('W' aktif), lalu wajah hilang 0,3 s harus mengirim '0'
        frames = [(True, 0.05)] * 36 + [(True, None)] * 10
        hasil = simulasi_jalur_kritis(frames)
        self.assertEqual(hasil[-1][1], '0')

    def test_mata_tertutup_tiga_detik_picu_w_dan_1(self):
        # 95 frame (>3 s) mata tertutup: 'W' di >=1 s, '1' di >=2 s
        frames = [(True, 0.05)] * 95
        hasil = simulasi_jalur_kritis(frames)
        t_w = next(t for t, k in hasil if k == 'W')
        t_1 = next(t for t, k in hasil if k == '1')
        self.assertGreaterEqual(t_w, 1.0)
        self.assertLess(t_w, 1.1)
        self.assertGreaterEqual(t_1, 2.0)
        self.assertLess(t_1, 2.1)

    def test_kamera_gagal_langsung_picu_alarm(self):
        # Frame kamera gagal (ret=False) harus langsung mengirim '1' (fail-safe)
        frames = [(True, 0.30)] * 5 + [(False, None)]
        hasil = simulasi_jalur_kritis(frames)
        self.assertEqual(hasil[-1][1], '1')


if __name__ == '__main__':
    unittest.main()