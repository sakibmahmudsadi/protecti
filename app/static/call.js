const $ = id => document.getElementById(id);
let ws, mic, out, stream, nextAt = 0, playing = [], last;

// The greeting has the buyer's name. Only a voice installed on this device may read it: online voices would send it away.
function greet() {
  const voice = speechSynthesis.getVoices().find(v => v.localService && v.lang.startsWith('bn'));
  if (!voice) return Promise.resolve();  // no local Bangla voice: the greeting stays as text on the page
  return new Promise(done => {
    const u = new SpeechSynthesisUtterance($('hello').textContent);
    u.voice = voice; u.lang = voice.lang; u.onend = u.onerror = done;
    speechSynthesis.speak(u); setTimeout(done, 12000);
  });
}
function play(buf) {
  const pcm = new Int16Array(buf), b = out.createBuffer(1, pcm.length, 24000);
  b.copyToChannel(Float32Array.from(pcm, v => v / 32768), 0);
  const s = out.createBufferSource(); s.buffer = b; s.connect(out.destination);
  nextAt = Math.max(nextAt, out.currentTime + 0.05); s.start(nextAt); nextAt += b.duration;
  playing.push(s); s.onended = () => { playing = playing.filter(x => x !== s); };
}
function write(who, text) {  // words arrive in pieces: grow the bubble until the speaker changes
  if (!last || last.dataset.who !== who) {
    last = Object.assign(document.createElement('p'), { className: 'bubble ' + (who === 'ai' ? 'shop' : 'customer') });
    last.dataset.who = who; $('log').append(last);
  }
  last.textContent += text;
}
function finish(text) {
  $('status').textContent = text; $('hang').hidden = true;
  stream?.getTracks().forEach(t => t.stop());
  if (mic?.state !== 'closed') mic?.close();
  setTimeout(() => { location.href = '/'; }, 4000);
}
$('answer').addEventListener('click', async () => {
  $('answer').hidden = true; $('status').textContent = 'Connecting…';
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
  } catch { $('status').textContent = 'The microphone is blocked. Allow it and try again.'; $('answer').hidden = false; return; }
  mic = new AudioContext({ sampleRate: 16000 }); out = new AudioContext({ sampleRate: 24000 });
  await mic.audioWorklet.addModule('/static/voice-worklet.js');
  await greet();
  const node = new AudioWorkletNode(mic, 'mic');
  mic.createMediaStreamSource(stream).connect(node);
  ws = new WebSocket(location.origin.replace('http', 'ws') + '/ws/call'); ws.binaryType = 'arraybuffer';
  let ready = false, over = false;
  node.port.onmessage = e => { if (ready && ws.readyState === 1) ws.send(e.data); };
  ws.onmessage = e => {
    if (typeof e.data !== 'string') return play(e.data);
    const m = JSON.parse(e.data);
    if (m.type === 'ready') { ready = true; $('status').textContent = 'On the call'; $('hang').hidden = false; }
    else if (m.type === 'ai' || m.type === 'buyer') write(m.type, m.text);
    else if (m.type === 'interrupted') { playing.forEach(s => s.stop()); playing = []; nextAt = 0; }
    else if (m.type === 'end') { over = true; setTimeout(() => finish(m.error || 'The call ended.'), Math.max(0, (nextAt - out.currentTime) * 1000)); }
  };
  ws.onclose = () => { if (!over) finish('The call could not start or was cut off.'); };
});
$('hang').addEventListener('click', () => { if (ws?.readyState === 1) ws.send('hangup'); });
