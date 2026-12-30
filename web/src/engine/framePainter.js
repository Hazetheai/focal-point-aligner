// Decoded video frames onto a small canvas, fast enough to play. In WebKit, drawing a video frame
// on a 2D canvas converts the whole frame first and holds up the page: a 4K clip gets 17 frames a
// second that way on a fast Mac. As a WebGL texture the same frame costs about a millisecond.
// Without WebGL the 2D canvas does it.

const VERTEX = `attribute vec2 p; uniform mat2 turn; varying vec2 at;
void main() { gl_Position = vec4(p, 0., 1.); at = turn * vec2(p.x, -p.y) * .5 + .5; }`
// Four samples a pixel: a 4K frame made small would shimmer with one.
const FRAGMENT = `precision highp float; varying vec2 at; uniform vec2 px; uniform sampler2D frame;
void main() { gl_FragColor = vec4(.25 * (texture2D(frame, at + px) + texture2D(frame, at - px)
  + texture2D(frame, at + vec2(px.x, -px.y)) + texture2D(frame, at + vec2(-px.x, px.y))).rgb, 1.); }`

/**
 * The picture's place in the frame for a point on the canvas, both measured from the middle (y down),
 * as a column-major mat2: the frame is turned clockwise by `rotation`, then mirrored by `flip`.
 */
export function turnMatrix(rotation = 0, flip = false) {
  const [c, s] = [[1, 0], [0, 1], [-1, 0], [0, -1]][((rotation / 90) % 4 + 4) % 4]
  const m = flip ? -1 : 1
  return [c * m, -s * m, s, c].map((v) => v + 0) // + 0: no −0
}

let shared // one for the whole app (a phone allows few); null when it cannot be made
function openGl() {
  if (shared && !shared.gl.isContextLost()) return shared
  if (shared === null) return null
  shared = null
  const canvas = document.createElement('canvas')
  const gl = canvas.getContext('webgl', { alpha: false, antialias: false, depth: false })
  if (!gl) return null
  const program = gl.createProgram()
  for (const [type, code] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = gl.createShader(type)
    gl.shaderSource(shader, code)
    gl.compileShader(shader)
    gl.attachShader(program, shader)
  }
  gl.linkProgram(program)
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null
  gl.useProgram(program)
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer())
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW)
  const p = gl.getAttribLocation(program, 'p')
  gl.enableVertexAttribArray(p)
  gl.vertexAttribPointer(p, 2, gl.FLOAT, false, 0, 0)
  gl.bindTexture(gl.TEXTURE_2D, gl.createTexture())
  for (const side of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, side, gl.LINEAR)
  for (const wrap of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, wrap, gl.CLAMP_TO_EDGE)
  shared = { canvas, gl, turn: gl.getUniformLocation(program, 'turn'), px: gl.getUniformLocation(program, 'px') }
  return shared
}

/** Give a canvas's memory back now: an iPhone has little for canvases, and frees it late. */
export function emptyCanvas(c) { c.width = 0; c.height = 0 }

/** paint(sample) → a canvas with the frame at width × height, rotation applied; it keeps the frame until the next but one.
 * paint.release(but): empty both canvases, except `but`. */
export function framePainter(width, height) {
  const out = [0, 1].map(() => {
    const c = document.createElement('canvas')
    c.width = width
    c.height = height
    return c.getContext('2d', { alpha: false })
  })
  let turn = 0
  let checked = false
  let flat = false // WebGL cannot take these frames: 2D from here on

  const paintGl = (sample) => {
    const g = openGl()
    if (!g) return null
    const { gl, canvas } = g
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height }
    gl.viewport(0, 0, width, height)
    const frame = sample.toVideoFrame()
    try {
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, frame)
    } finally {
      frame.close()
    }
    const [across, down] = sample.rotation % 180 ? [height, width] : [width, height] // output px along the frame's own sides
    gl.uniformMatrix2fv(g.turn, false, turnMatrix(sample.rotation, sample.flip))
    gl.uniform2f(g.px, 0.25 / across, 0.25 / down)
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4)
    if (!checked) {
      checked = true // once: asking waits for the graphics chip
      if (gl.getError() !== gl.NO_ERROR) return null
    }
    return canvas
  }

  const paint = (sample) => {
    turn = 1 - turn
    const ctx = out[turn]
    let picture = null
    if (!flat) {
      try { picture = paintGl(sample) } catch { /* 2D below */ }
      flat = !picture
    }
    if (picture) ctx.drawImage(picture, 0, 0)
    else sample.drawWithFit(ctx, { fit: 'fill' })
    return ctx.canvas
  }
  paint.release = (but) => { for (const { canvas } of out) if (canvas !== but) emptyCanvas(canvas) }
  return paint
}
