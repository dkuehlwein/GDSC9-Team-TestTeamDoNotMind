// Make the voice-over with ElevenLabs from the "Draft 4 line" column of ../voiceover.md.
//
//   set -a; . <private env file with ELEVENLABS_API_KEY>; set +a
//   node tools/make_voice.mjs george [lily river]
//
// Writes assets/voice/<voice>/line-NN.mp3 and line-NN.json (character timestamps). Never
// writes or prints the key. Skips a line whose audio already exists for the same text.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const VOICES = {
  george: "JBFqnCBsd6RMkjVDRZzb",
  lily: "pFZP5JQG7iQjIQuC4Bku",
  river: "SAz9YHcvj6GT2YYXdXww",
};
const MODEL = "eleven_multilingual_v2";
const key = process.env.ELEVENLABS_API_KEY;
if (!key) throw new Error("ELEVENLABS_API_KEY is not set");

// The table rows: | slot | max | draft 3 line | draft 4 line | words |
const md = fs.readFileSync(path.join(here, "../../voiceover.md"), "utf8");
const lines = md
  .split("\n")
  .filter((l) => /^\| \d+-\d+ /.test(l))
  .map((l) => {
    const c = l.split("|").map((s) => s.trim());
    return { slot: c[1], text: c[4] };
  });
if (lines.length !== 10) throw new Error(`expected 10 lines, found ${lines.length}`);

let chars = 0;
for (const name of process.argv.slice(2)) {
  const id = VOICES[name];
  if (!id) throw new Error(`unknown voice ${name}`);
  const dir = path.join(here, "../assets/voice", name);
  fs.mkdirSync(dir, { recursive: true });
  for (const [i, { slot, text }] of lines.entries()) {
    const base = path.join(dir, `line-${String(i + 1).padStart(2, "0")}`);
    if (fs.existsSync(base + ".json") && JSON.parse(fs.readFileSync(base + ".json", "utf8")).text === text) continue;
    const res = await fetch(
      `https://api.elevenlabs.io/v1/text-to-speech/${id}/with-timestamps?output_format=mp3_44100_128`,
      {
        method: "POST",
        headers: { "xi-api-key": key, "content-type": "application/json" },
        body: JSON.stringify({
          text,
          model_id: MODEL,
          voice_settings: { stability: 0.5, similarity_boost: 0.75, style: 0, use_speaker_boost: true },
        }),
      },
    );
    if (!res.ok) throw new Error(`${name} line ${i + 1}: ${res.status} ${(await res.text()).slice(0, 200)}`);
    const j = await res.json();
    fs.writeFileSync(base + ".mp3", Buffer.from(j.audio_base64, "base64"));
    fs.writeFileSync(base + ".json", JSON.stringify({ slot, text, model: MODEL, voice: name, alignment: j.alignment }, null, 1));
    chars += text.length;
    console.log(name, i + 1, slot, `${text.length} chars`);
  }
}
console.log("characters sent:", chars);
