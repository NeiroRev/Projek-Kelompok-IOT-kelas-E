// Templat kredensial. Salin berkas ini menjadi secrets.h di folder yang sama, lalu isi nilainya.
// secrets.h tidak ikut di-commit (lihat .gitignore), jadi kredensial tidak masuk ke repositori publik.
#pragma once

const char* WIFI_SSID = "ISI_NAMA_HOTSPOT";          // WiFi 2.4 GHz
const char* WIFI_PASS = "ISI_PASSWORD_HOTSPOT";
const char* TB_TOKEN  = "ISI_ACCESS_TOKEN_THINGSBOARD"; // Access token device di ThingsBoard Cloud
