import { useMemo } from 'react'
import qrcode from 'qrcode-generator'

/** A QR code drawn as SVG squares (qrcode-generator 1.4.4, byte mode, UTF-8, error correction M). */
export function QrCode({ text, size = 240, label }: { text: string; size?: number; label: string }) {
  const cells = useMemo(() => {
    qrcode.stringToBytes = qrcode.stringToBytesFuncs['UTF-8']
    const qr = qrcode(0, 'M')
    qr.addData(text, 'Byte')
    qr.make()
    const count = qr.getModuleCount()
    const dark: string[] = []
    for (let row = 0; row < count; row++) for (let col = 0; col < count; col++) if (qr.isDark(row, col)) dark.push(`M${col} ${row}h1v1h-1z`)
    return { count, path: dark.join('') }
  }, [text])
  const quiet = 4
  const view = cells.count + quiet * 2
  return <svg className="studio-qr" role="img" aria-label={label} width={size} height={size} viewBox={`${-quiet} ${-quiet} ${view} ${view}`} shapeRendering="crispEdges">
    <rect x={-quiet} y={-quiet} width={view} height={view} fill="#ffffff" />
    <path d={cells.path} fill="#1f1a17" />
  </svg>
}
