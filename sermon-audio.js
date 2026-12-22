/* Audio engine for the Sermon Export page. Used by the page (playback) and by
   sermon-worker.js (scan and export). Files are read a piece at a time, so a
   recording of several gigabytes never has to fit in memory.

   Loudness follows ITU-R BS.1770 (LUFS), the same measure Audacity's Loudness
   Normalization uses. Mono counts as playing from two speakers. */
(function (root) {
  "use strict";

  // ---------- reading WAV ----------

  const UNREADABLE = "The browser couldn't read that file. If REAPER is still recording to it, stop first. " +
    "If it's in iCloud, Dropbox or on another drive, copy it to the Desktop and choose it again.";

  /** One piece of a file. A drive waking up can fail once, so try again. */
  async function piece(blob, from, to) {
    for (let tries = 0; ; tries++) {
      try { return await blob.slice(from, to).arrayBuffer(); }
      catch (e) {
        if (tries === 2) throw new Error(UNREADABLE);
        await new Promise(r => setTimeout(r, 400));
      }
    }
  }
  async function bytes(blob, start, length) {
    // The worker's stand-in for a file (sermon-worker.js) retries on the page's side.
    return new Uint8Array(await (blob instanceof Blob ? piece(blob, start, start + length) : blob.slice(start, start + length).arrayBuffer()));
  }
  const text = (b, at) => String.fromCharCode(b[at], b[at + 1], b[at + 2], b[at + 3]);

  /** Returns null if this isn't a WAV this page can read directly. */
  async function openWav(blob) {
    const head = await bytes(blob, 0, 12);
    if (head.length < 12 || text(head, 8) !== "WAVE") return null;
    const kind = text(head, 0);
    if (kind !== "RIFF" && kind !== "RF64" && kind !== "BW64") return null;

    let at = 12, bigData = 0, format = null;
    while (at + 8 <= blob.size) {
      const b = await bytes(blob, at, 72);
      if (b.length < 8) break;
      const v = new DataView(b.buffer), id = text(b, 0);
      let size = v.getUint32(4, true);
      if (id === "ds64" && b.length >= 24) bigData = Number(v.getBigUint64(16, true));
      if (id === "fmt ") {
        let tag = v.getUint16(8, true);
        if (tag === 0xfffe && size >= 26) tag = v.getUint16(32, true);
        format = { float: tag === 3, pcm: tag === 1, channels: v.getUint16(10, true), rate: v.getUint32(12, true),
                   frame: v.getUint16(20, true), bits: v.getUint16(22, true) };
      }
      if (id === "data") {
        if (!format) return null;
        const start = at + 8, left = blob.size - start;
        if (size === 0xffffffff && bigData) size = bigData;
        // A recording that was never closed properly has no length in its header.
        if (!size || size > left) size = left;
        const ok = (format.pcm && [16, 24, 32].includes(format.bits)) || (format.float && [32, 64].includes(format.bits));
        if (!ok || !format.channels || !format.rate || format.frame !== format.channels * format.bits / 8) return null;
        return { blob, start, rate: format.rate, channels: format.channels, frame: format.frame, bits: format.bits,
                 float: format.float, frames: Math.floor(size / format.frame) };
      }
      at += 8 + size + (size & 1);
    }
    return null;
  }

  /** Samples for the wanted channels, as one Float32Array per channel. */
  async function read(wav, first, count, channels) {
    count = Math.max(0, Math.min(count, wav.frames - first));
    const raw = await bytes(wav.blob, wav.start + first * wav.frame, count * wav.frame);
    count = Math.floor(raw.length / wav.frame);
    const view = new DataView(raw.buffer), step = wav.frame, width = wav.bits / 8;
    return channels.map(channel => {
      const out = new Float32Array(count);
      let p = channel * width, i;
      if (wav.bits === 24) for (i = 0; i < count; i++, p += step) out[i] = ((raw[p] << 8 | raw[p + 1] << 16 | raw[p + 2] << 24) >> 8) / 8388608;
      else if (wav.bits === 16) for (i = 0; i < count; i++, p += step) out[i] = view.getInt16(p, true) / 32768;
      else if (wav.bits === 64) for (i = 0; i < count; i++, p += step) out[i] = view.getFloat64(p, true);
      else if (wav.float) for (i = 0; i < count; i++, p += step) out[i] = view.getFloat32(p, true);
      else for (i = 0; i < count; i++, p += step) out[i] = view.getInt32(p, true) / 2147483648;
      if (wav.float) for (i = 0; i < count; i++) if (!Number.isFinite(out[i])) out[i] = 0;
      return out;
    });
  }

  // ---------- loudness ----------

  function weighting(rate) {
    let K = Math.tan(Math.PI * 1681.974450955533 / rate), Q = 0.7071752369554196;
    const Vh = Math.pow(10, 3.999843853973347 / 20), Vb = Math.pow(Vh, 0.4996667741545416);
    let a = 1 + K / Q + K * K;
    const shelf = [(Vh + Vb * K / Q + K * K) / a, 2 * (K * K - Vh) / a, (Vh - Vb * K / Q + K * K) / a, 2 * (K * K - 1) / a, (1 - K / Q + K * K) / a];
    K = Math.tan(Math.PI * 38.13547087602444 / rate); Q = 0.5003270373238773;
    a = 1 + K / Q + K * K;
    return [shelf, [1, -2, 1, 2 * (K * K - 1) / a, (1 - K / Q + K * K) / a]];
  }

  /** Mean weighted energy of one channel for every 0.1 s. */
  class Meter {
    constructor(rate) {
      [this.s, this.h] = weighting(rate);
      this.z = [0, 0, 0, 0]; this.hop = Math.round(rate / 10); this.sum = 0; this.n = 0; this.hops = [];
    }
    push(x) {
      const [b0, b1, b2, a1, a2] = this.s, [, , , c1, c2] = this.h;
      let [z1, z2, y1, y2] = this.z, sum = this.sum, n = this.n;
      for (let i = 0; i < x.length; i++) {
        const v = x[i], s = b0 * v + z1;
        z1 = b1 * v - a1 * s + z2; z2 = b2 * v - a2 * s;
        const y = s + y1;
        y1 = -2 * s - c1 * y + y2; y2 = s - c2 * y;
        sum += y * y;
        if (++n === this.hop) { this.hops.push(sum / n); sum = 0; n = 0; }
      }
      this.z = [z1, z2, y1, y2]; this.sum = sum; this.n = n;
    }
  }

  /** Integrated loudness from 0.1 s energies already summed over channels. */
  function loudness(hops, from = 0, to = hops.length) {
    const blocks = [];
    for (let i = from; i + 4 <= to; i++) blocks.push((hops[i] + hops[i + 1] + hops[i + 2] + hops[i + 3]) / 4);
    const mean = list => list.reduce((a, b) => a + b, 0) / list.length, lufs = e => -0.691 + 10 * Math.log10(e);
    const heard = blocks.filter(e => lufs(e) > -70);
    if (!heard.length) return -Infinity;
    const gate = mean(heard) / 10;
    return lufs(mean(heard.filter(e => e > gate)));
  }

  // ---------- finding the message ----------

  const HOPS = 10;                              // energies per second
  const SPLIT_SECONDS = 45;                     // a longer silence means separate talks...
  const CLOSING_SECONDS = 150;                  // ...except at the end, so a closing prayer isn't lost
  const ALSO_MESSAGE = 5 * 60;                  // a second talk this long (after a video, say) belongs too

  /** Finds talking in one person's microphone track. Returns { main, others },
      each a { start, end } in seconds from first word to last word, or null.
      `main` is the longest talk; short separate remarks land in `others`.
      `main.restart` is set if it opens with a short remark and then a pause. */
  function findTalk(hops) {
    const level = loudness(hops);
    if (!Number.isFinite(level)) return null;
    // Within 20 dB of his normal voice: above room noise, below any real word.
    const floor = Math.pow(10, (level - 20 + 0.691) / 10), before = new Uint32Array(hops.length + 1);
    for (let i = 0; i < hops.length; i++) before[i + 1] = before[i] + (hops[i] > floor ? 1 : 0);
    const talks = [];
    for (let i = 0; i < hops.length; i++) {
      if (hops[i] <= floor) continue;
      // A lone click or the thump of a mute switch isn't a word.
      if (before[Math.min(hops.length, i + 20)] - before[Math.max(0, i - 20)] < 4) continue;
      const last = talks[talks.length - 1];
      if (last && i - last.to < SPLIT_SECONDS * HOPS) { 
        if (i - last.to >= 10 * HOPS && last.to - last.from <= 60 * HOPS) { last.quiet = last.to; last.restart = i; }
        last.to = i + 1; last.voiced++;
      }
      else talks.push({ from: i, to: i + 1, voiced: 1 });
    }
    const real = talks.filter(t => t.voiced >= 10);
    if (!real.length) return null;
    const size = t => t.to - t.from, longest = real.reduce((a, b) => size(b) > size(a) ? b : a);
    const kept = real.filter(t => t === longest || size(t) >= ALSO_MESSAGE * HOPS);
    for (const t of real) {
      const end = kept[kept.length - 1];
      if (t.from > end.to && t.from - end.to < CLOSING_SECONDS * HOPS) kept.push(t);
    }
    const seconds = (from, to) => ({ start: from / HOPS, end: to / HOPS });
    return {
      main: { ...seconds(kept[0].from, kept[kept.length - 1].to), quiet: kept[0].quiet / HOPS, restart: kept[0].restart / HOPS },
      others: real.filter(t => t.to < kept[0].from || t.from > kept[kept.length - 1].to).map(t => seconds(t.from, t.to))
    };
  }

  // ---------- processing ----------

  /** Whole-number downsampling (96 kHz to 48 kHz), because MP3 stops at 48 kHz. */
  class Decimator {
    constructor(factor) {
      const half = 18 * factor, taps = new Float64Array(half * 2 + 1), cut = 0.48 / factor;
      let sum = 0;
      for (let i = -half; i <= half; i++) {
        const w = 0.42 + 0.5 * Math.cos(Math.PI * i / half) + 0.08 * Math.cos(2 * Math.PI * i / half);
        sum += taps[i + half] = w * (i ? Math.sin(2 * Math.PI * cut * i) / (Math.PI * i) : 2 * cut);
      }
      this.taps = taps.map(t => t / sum); this.factor = factor; this.half = half;
      this.tail = new Float32Array(half);        // silence before the first sample
      this.next = half;                          // center of the next output, within tail + input
    }
    push(x, last) {
      const size = this.tail.length + x.length, all = new Float32Array(size + (last ? this.half : 0));
      all.set(this.tail); all.set(x, this.tail.length);
      const { taps, half, factor } = this;
      let c = this.next, n = 0;
      const out = new Float32Array(Math.max(0, Math.ceil((all.length - half - c) / factor)));
      for (; c + half < all.length; c += factor) {
        let v = taps[half] * all[c];
        for (let k = 1; k <= half; k++) v += taps[half + k] * (all[c - k] + all[c + k]);   // same both sides
        out[n++] = v;
      }
      const keep = Math.min(c - half, all.length);
      this.tail = all.slice(keep); this.next = c - keep;
      return out;
    }
  }

  /** Turns down only the moments that would go over the ceiling, looking ahead
      so the change is smooth. Channels move together. */
  class Limiter {
    constructor(rate, ceiling, channels) {
      const n = this.n = Math.round(rate * 0.005);
      this.ceiling = ceiling; this.release = 1 - Math.exp(-1 / (rate * 0.08));
      this.delay = Array.from({ length: channels }, () => new Float32Array(n));
      this.env = new Float64Array(n).fill(1); this.sum = n; this.level = 1; this.lowest = 1;
      this.qi = new Float64Array(n + 1); this.qv = new Float64Array(n + 1); this.head = 0; this.count = 0;
      this.t = 0; this.skip = n - 1;
    }
    push(x, last) {
      const n = this.n, cap = n + 1, size = x[0].length + (last ? n - 1 : 0), drop = Math.min(this.skip, size);
      const out = x.map(() => new Float32Array(size - drop));
      for (let i = 0; i < size; i++) {
        const slot = this.t % n;
        let peak = 0;
        for (let c = 0; c < x.length; c++) {
          const v = i < x[c].length ? x[c][i] : 0;
          this.delay[c][slot] = v;
          if (v > peak) peak = v; else if (-v > peak) peak = -v;
        }
        const need = peak > this.ceiling ? this.ceiling / peak : 1;
        while (this.count && this.qv[(this.head + this.count - 1) % cap] >= need) this.count--;
        const end = (this.head + this.count) % cap;
        this.qv[end] = need; this.qi[end] = this.t; this.count++;
        if (this.qi[this.head] <= this.t - n) { this.head = (this.head + 1) % cap; this.count--; }
        this.level = Math.min(this.qv[this.head], this.level + (1 - this.level) * this.release);
        this.sum += this.level - this.env[slot]; this.env[slot] = this.level;
        if (this.level < this.lowest) this.lowest = this.level;
        this.t++;
        if (i >= drop) {
          const gain = Math.min(1, this.sum / n), from = this.t % n;
          for (let c = 0; c < x.length; c++) out[c][i - drop] = this.delay[c][from] * gain;
        }
      }
      this.skip -= drop;
      return out;
    }
  }

  function mix(data, mono) {
    if (!mono || data.length === 1) return data;
    const [a, b] = data, out = new Float32Array(a.length);
    for (let i = 0; i < out.length; i++) out[i] = (a[i] + b[i]) / 2;
    return [out];
  }

  root.SermonAudio = { openWav, read, piece, Meter, loudness, findTalk, Decimator, Limiter, mix };
}(self));
