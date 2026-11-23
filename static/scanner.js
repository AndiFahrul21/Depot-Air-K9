/* Pemindai QR voucher: kamera langsung atau unggah gambar.
 * Memakai jsQR (static/jsQR.js). Semua proses di browser, gambar tidak dikirim ke server.
 * Pasang: <div data-scanner data-target="textarea[name=token]"> ... lihat templates/_pemindai.html */
(function () {
  'use strict';

  function mulai(root) {
    var target = document.querySelector(root.getAttribute('data-target'));
    var btnKamera = root.querySelector('[data-aksi=kamera]');
    var btnBerkas = root.querySelector('[data-aksi=berkas]');
    var btnTutup = root.querySelector('[data-aksi=tutup]');
    var input = root.querySelector('input[type=file]');
    var panel = root.querySelector('.scan-panel');
    var video = root.querySelector('video');
    var info = root.querySelector('.scan-info');
    var stream = null, jalan = false, kanvas = document.createElement('canvas');
    var ctx = kanvas.getContext('2d', { willReadFrequently: true });

    function pesan(teks, jenis) {
      info.textContent = teks || '';
      info.className = 'scan-info' + (jenis ? ' ' + jenis : '');
    }

    function isiKode(teks) {
      target.value = teks;
      // memicu pembaca nominal otomatis di halaman petugas
      target.dispatchEvent(new Event('input', { bubbles: true }));
      target.dispatchEvent(new Event('change', { bubbles: true }));
      pesan('Kode voucher terbaca dan sudah diisikan ke kotak di atas.', 'ok');
    }

    function baca(data, w, h) {
      var r = window.jsQR(data, w, h, { inversionAttempts: 'attemptBoth' });
      return r && r.data ? r.data.trim() : null;
    }

    /* ---------- kamera ---------- */
    function berhenti() {
      jalan = false;
      if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); stream = null; }
      video.srcObject = null;
      panel.hidden = true;
      btnKamera.hidden = false;
    }

    function putaran() {
      if (!jalan) { return; }
      if (video.readyState === video.HAVE_ENOUGH_DATA && video.videoWidth) {
        var skala = Math.min(1, 1000 / video.videoWidth);
        kanvas.width = Math.round(video.videoWidth * skala);
        kanvas.height = Math.round(video.videoHeight * skala);
        ctx.drawImage(video, 0, 0, kanvas.width, kanvas.height);
        var gambar = ctx.getImageData(0, 0, kanvas.width, kanvas.height);
        var hasil = baca(gambar.data, kanvas.width, kanvas.height);
        if (hasil) { berhenti(); isiKode(hasil); return; }
      }
      requestAnimationFrame(putaran);
    }

    btnKamera.addEventListener('click', function () {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        pesan('Kamera tidak bisa dipakai di sini. Browser butuh alamat HTTPS (atau localhost). Gunakan "Unggah gambar" sebagai gantinya.', 'fail');
        return;
      }
      pesan('Meminta izin kamera…');
      navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 720 } },
        audio: false
      }).then(function (s) {
        stream = s;
        video.srcObject = s;
        video.setAttribute('playsinline', 'true');
        return video.play();
      }).then(function () {
        panel.hidden = false;
        btnKamera.hidden = true;
        pesan('Arahkan kamera ke kode QR voucher. Jaga agar seluruh kotak QR terlihat.');
        jalan = true;
        requestAnimationFrame(putaran);
      }).catch(function (e) {
        berhenti();
        var ditolak = e && (e.name === 'NotAllowedError' || e.name === 'SecurityError');
        pesan(ditolak ? 'Izin kamera ditolak. Izinkan kamera di pengaturan browser, atau pakai "Unggah gambar".'
                      : 'Kamera tidak ditemukan atau sedang dipakai aplikasi lain. Coba "Unggah gambar".', 'fail');
      });
    });

    btnTutup.addEventListener('click', function () { berhenti(); pesan(''); });

    /* ---------- unggah gambar ---------- */
    btnBerkas.addEventListener('click', function () { input.click(); });

    input.addEventListener('change', function () {
      var f = input.files && input.files[0];
      input.value = '';
      if (!f) { return; }
      if (f.type.indexOf('image/') !== 0) { pesan('Berkas harus berupa gambar (PNG, JPG, dll).', 'fail'); return; }
      if (f.size > 15 * 1024 * 1024) { pesan('Gambar terlalu besar (maksimal 15 MB).', 'fail'); return; }
      pesan('Membaca gambar…');
      var url = URL.createObjectURL(f);
      var img = new Image();
      img.onload = function () {
        URL.revokeObjectURL(url);
        // Coba beberapa ukuran: tangkapan layar besar atau foto beresolusi tinggi kadang gagal di satu skala.
        var dasar = Math.min(1, 1600 / Math.max(img.naturalWidth, img.naturalHeight));
        var hasil = null;
        [1, 0.6, 0.35].some(function (k) {
          var w = Math.max(1, Math.round(img.naturalWidth * dasar * k));
          var h = Math.max(1, Math.round(img.naturalHeight * dasar * k));
          kanvas.width = w; kanvas.height = h;
          ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, w, h); // latar putih untuk PNG transparan
          ctx.drawImage(img, 0, 0, w, h);
          hasil = baca(ctx.getImageData(0, 0, w, h).data, w, h);
          return !!hasil;
        });
        if (hasil) { isiKode(hasil); }
        else { pesan('Kode QR tidak ditemukan di gambar. Pastikan seluruh QR terlihat jelas dan tidak terpotong, lalu coba lagi.', 'fail'); }
      };
      img.onerror = function () { URL.revokeObjectURL(url); pesan('Gambar tidak bisa dibuka.', 'fail'); };
      img.src = url;
    });

    window.addEventListener('pagehide', berhenti);
  }

  document.querySelectorAll('[data-scanner]').forEach(mulai);
})();