// React hoists this into <head>. FastAPI also sends `X-Robots-Tag: noindex` for Admin paths.
export function Noindex() {
  return <meta name="robots" content="noindex" />
}
