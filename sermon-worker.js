/* Background work for the Sermon Export page: scanning a recording, and
   turning the chosen part into an MP3. See sermon-audio.js. */
"use strict";
if (!self.SermonAudio) importScripts("sermon-audio.js?v=20261222-1", "lame.js?v=1.2.7");
const A = self.SermonAudio;

const CHUNK_SECONDS = 8;
const PEAKS_PER_SECOND = 100;
const CEILING = Math.pow(10, -2 / 20);         // leaves room for what MP3 adds back
const FADE_SECONDS = 0.03;                     // just enough that a cut never clicks
const ENCODER_LEVEL = 0.95;                    // lame.js turns everything down by this much
const MP3_RATES = [8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000];

/** Waveform peaks and loudness for the whole file. */
async function scan(wav, channels, report) {
  const peaks = new Float32Array(Math.ceil(wav.frames * PEAKS_PER_SECOND / wav.rate));
  const meters = channels.map(() => new A.Meter(wav.rate)), middle = new A.Meter(wav.rate);
  const size = CHUNK_SECONDS * wav.rate;
  for (let at = 0; at < wav.frames; at += size) {
    const data = await A.read(wav, at, size, channels);
    if (!data[0].length) break;
    data.forEach((x, c) => {
      for (let i = 0; i < x.length; i++) {
        const v = Math.abs(x[i]), p = Math.floor((at + i) * PEAKS_PER_SECOND / wav.rate);
        if (v > peaks[p]) peaks[p] = v;
      }
      meters[c].push(x);
    });
    if (channels.length > 1) middle.push(A.mix(data, true)[0]);
    report(Math.min(1, (at + size) / wav.frames));
  }
  const first = meters[0].hops, second = meters[1] && meters[1].hops;
  return {
    peaks,
    mono: Float64Array.from(channels.length > 1 ? middle.hops : first, e => 2 * e),
    stereo: second ? Float64Array.from(first, (e, i) => e + second[i]) : null
  };
}

/** Runs the chosen part through trim, level and limiter; `sink` gets the result. */
async function process(wav, job, gain, sink, report) {
  const from = Math.round(job.start * wav.rate), to = Math.min(wav.frames, Math.round(job.end * wav.rate));
  const factor = wav.rate > 48000 ? wav.rate / (wav.rate % 48000 ? 44100 : 48000) : 1, rate = wav.rate / factor;
  if (!MP3_RATES.includes(rate)) throw new Error("MP3 can't use this recording's sample rate (" + wav.rate + " Hz).");
  const size = CHUNK_SECONDS * wav.rate, fade = Math.round(FADE_SECONDS * wav.rate), outputs = job.mono ? 1 : job.channels.length;
  const shrink = factor > 1 ? Array.from({ length: outputs }, () => new A.Decimator(factor)) : null;
  const limiter = new A.Limiter(rate, CEILING, outputs);
  for (let at = from; at < to; at += size) {
    let data = A.mix(await A.read(wav, at, Math.min(size, to - at), job.channels), job.mono);
    const last = at + size >= to;
    for (const x of data) for (let i = 0; i < x.length; i++) {
      const edge = Math.min(at + i - from, to - 1 - at - i);
      x[i] *= edge < fade ? gain * edge / fade : gain;
    }
    if (shrink) data = data.map((x, c) => shrink[c].push(x, last));
    sink(limiter.push(data, last), rate);
    report(Math.min(1, (at + size - from) / (to - from)));
  }
  return limiter.lowest;
}

function meterSink() {
  let meters = null;
  return {
    push(data, rate) {
      if (!meters) meters = data.map(() => new A.Meter(rate));
      data.forEach((x, c) => meters[c].push(x));
    },
    value() {
      const hops = meters[0].hops;
      return A.loudness(hops.map((e, i) => meters.length > 1 ? e + meters[1].hops[i] : 2 * e));
    }
  };
}

/** Title, speaker and date, shown by phones and podcast apps (ID3v2.3). */
function tags(values) {
  const parts = [];
  for (const [id, value] of Object.entries(values)) {
    if (!value) continue;
    const body = new Uint8Array(11 + 2 + value.length * 2), view = new DataView(body.buffer);
    for (let i = 0; i < 4; i++) body[i] = id.charCodeAt(i);
    view.setUint32(4, 3 + value.length * 2);
    body[10] = 1; body[11] = 0xff; body[12] = 0xfe;
    for (let i = 0; i < value.length; i++) view.setUint16(13 + i * 2, value.charCodeAt(i), true);
    parts.push(body);
  }
  if (!parts.length) return [];
  const size = parts.reduce((n, p) => n + p.length, 0);
  return [new Uint8Array([0x49, 0x44, 0x33, 3, 0, 0, size >> 21 & 127, size >> 14 & 127, size >> 7 & 127, size & 127]), ...parts];
}

async function exportMp3(wav, job, report) {
  let gain = Math.pow(10, (job.target - job.measured) / 20);

  // Practice run. Holding peaks down can cost a little loudness; add it back.
  const trial = meterSink();
  const lowest = await process(wav, job, gain, (d, r) => trial.push(d, r), p => report(p * 0.35));
  const short = job.target - trial.value();
  if (lowest < 1 && short > 0.05) gain *= Math.pow(10, Math.min(short, 3) / 20);

  const parts = tags(job.tags), final = meterSink();
  let encoder = null;
  const toInt = x => {
    const out = new Int16Array(x.length);
    for (let i = 0; i < x.length; i++) out[i] = Math.max(-32768, Math.min(32767, Math.round(x[i] / ENCODER_LEVEL * 32767)));
    return out;
  };
  await process(wav, job, gain, (data, rate) => {
    final.push(data, rate);
    if (!encoder) encoder = new lamejs.Mp3Encoder(data.length, rate, job.kbps);
    const pcm = data.map(toInt);
    for (let i = 0; i < pcm[0].length; i += 1152) {
      const out = encoder.encodeBuffer(...pcm.map(x => x.subarray(i, i + 1152)));
      if (out.length) parts.push(new Uint8Array(out));
    }
  }, p => report(0.35 + p * 0.65));
  parts.push(new Uint8Array(encoder.flush()));
  return { parts, loudness: final.value() };
}

// Safari can refuse to let a worker read a file the person picked, so the page
// does all the reading and this worker asks it for each piece.
const reads = new Map();
let readCount = 0;
function throughPage(id) {
  return { slice: (from, to) => ({ arrayBuffer: () => new Promise((done, fail) => {
    reads.set(++readCount, { done, fail });
    self.postMessage({ id, read: readCount, from, to });
  }) }) };
}

self.onmessage = async ({ data }) => {
  if (data.read) {
    const { done, fail } = reads.get(data.read);
    reads.delete(data.read);
    if (data.error) fail(new Error(data.error)); else done(data.bytes);
    return;
  }
  data.wav.blob = throughPage(data.id);
  const report = done => self.postMessage({ id: data.id, progress: done });
  try {
    const run = data.type === "scan" ? scan(data.wav, data.channels, report) : exportMp3(data.wav, data.job, report);
    self.postMessage({ id: data.id, result: await run });
  } catch (error) {
    self.postMessage({ id: data.id, error: error && error.message || String(error) });
  }
};
