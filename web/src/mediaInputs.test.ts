import { expect, test } from 'vitest'

// Spec §12, Media input: the Recipe photo (spec §9, admin/PhotoStep.tsx) is the only file,
// image, audio or video input on the site. This fails when another page takes a file, a drop,
// a pasted file, the camera or the microphone. (api/tests/test_media_inputs.py guards the API.)

const sources = import.meta.glob(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}'], {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>

const MEDIA = [
  /type=["']file["']/,
  /type:\s*["']file["']/,
  /getUserMedia|getDisplayMedia|MediaRecorder|SpeechRecognition/,
  /<video|<audio/,
  /FileReader|showOpenFilePicker/,
  /dataTransfer|onDrop|ondrop/,
  /clipboardData\??\.(files|items)/,
]

test('only the photo step takes a file', () => {
  expect(Object.keys(sources).length).toBeGreaterThan(20)
  const found = Object.entries(sources)
    .filter(([, text]) => MEDIA.some((pattern) => pattern.test(text)))
    .map(([path]) => path)
  expect(found).toEqual(['./admin/PhotoStep.tsx'])
})
