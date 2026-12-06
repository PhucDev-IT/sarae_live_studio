import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, CornerDownRight, Scissors, Trash2, X } from 'lucide-react'
import { studioClient, type CutJob, type CutMode, type Media, type MediaMarker } from '../../services/studio'
import { ErrorNotice, Modal, errorMessage } from './ui'
import { clock, parseClock } from './MarkerEditor'

type Range = { key: number; start_ms: number; end_ms: number }
type Phase = 'edit' | 'confirm' | 'running' | 'finished'
const modes: Record<CutMode, { label: string; help: string }> = {
  fast: { label: 'Cắt nhanh', help: 'Xong trong vài giây (cả video dài vài tiếng), giữ nguyên chất lượng. Chỗ nối có thể lệch 1–3 giây: Studio bỏ dư một chút phần giữ lại, không để sót đoạn bạn muốn bỏ.' },
  precise: { label: 'Cắt chính xác', help: 'Đúng chỗ bạn chọn, nhưng phải xử lý lại cả video bằng card đồ họa: mỗi giờ video mất khoảng 3–4 phút (máy không có card thì lâu hơn). Không làm được khi đang LIVE.' },
}

/** Sorted, merged ranges (what the Core will remove). */
function merged(ranges: Range[]): Range[] {
  const result: Range[] = []
  for (const range of [...ranges].sort((a, b) => a.start_ms - b.start_ms)) {
    const last = result.at(-1)
    if (last && range.start_ms <= last.end_ms) last.end_ms = Math.max(last.end_ms, range.end_ms)
    else result.push({ ...range })
  }
  return result
}

/** Cut parts out of a library video. The video is replaced; its pin markers and overlays move with the cut. */
export function CutEditor({ media, onClose }: { media: Media; onClose: () => void }) {
  const [url, setUrl] = useState('')
  const [markers, setMarkers] = useState<MediaMarker[]>([])
  const [duration, setDuration] = useState((media.duration_seconds ?? 0) * 1000)
  const [now, setNow] = useState(0)
  const [ranges, setRanges] = useState<Range[]>([])
  const [pending, setPending] = useState<number | null>(null)
  const [skip, setSkip] = useState(true)
  const [mode, setMode] = useState<CutMode>('fast')
  const [phase, setPhase] = useState<Phase>('edit')
  const [job, setJob] = useState<CutJob | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const video = useRef<HTMLVideoElement>(null)
  const nextKey = useRef(1)

  // A cut of this video already running (the window was closed meanwhile): show its progress.
  useEffect(() => {
    void studioClient.cutStatus().then(current => {
      if (current?.media_id === media.id && current.state === 'running') { setJob(current); setPhase('running') }
    }).catch(() => {})
  }, [media.id])

  useEffect(() => {
    let alive = true
    void Promise.all([studioClient.mediaUrl(media.id), studioClient.listMarkers(media.id)]).then(([nextUrl, list]) => {
      if (!alive) return
      setUrl(nextUrl)
      setMarkers(list)
    }).catch(cause => { if (alive) setError(errorMessage(cause)) })
    return () => { alive = false }
  }, [media.id, attempt])

  useEffect(() => {
    if (phase !== 'running') return
    const timer = window.setInterval(() => {
      void studioClient.cutStatus().then(current => {
        if (!current || current.media_id !== media.id) return
        setJob(current)
        if (current.state !== 'running') setPhase('finished')
      }).catch(cause => setError(errorMessage(cause)))
    }, 800)
    return () => window.clearInterval(timer)
  }, [phase, media.id])

  const removed = merged(ranges)
  const removedMs = removed.reduce((total, range) => total + Math.min(range.end_ms, duration) - range.start_ms, 0)
  const length = Math.max(duration, 1)
  const seek = (ms: number) => { const value = Math.max(0, Math.min(ms, duration)); if (video.current) video.current.currentTime = value / 1000; setNow(value) }

  const markStart = useCallback(() => setPending(Math.round(now)), [now])
  const markEnd = useCallback(() => {
    if (pending === null) return
    const start = Math.min(pending, Math.round(now)), end = Math.max(pending, Math.round(now))
    if (end - start >= 100) setRanges(list => [...list, { key: nextKey.current++, start_ms: start, end_ms: end }])
    setPending(null)
  }, [pending, now])

  useEffect(() => {
    if (phase !== 'edit') return
    const onKey = (event: KeyboardEvent) => {
      const tag = (event.target as HTMLElement | null)?.tagName
      if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return
      if (event.key === '[') { event.preventDefault(); markStart() }
      if (event.key === ']') { event.preventDefault(); markEnd() }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [phase, markStart, markEnd])

  const onTime = (ms: number) => {
    setNow(ms)
    // Preview the result: playing jumps over the parts that will be cut.
    const player = video.current
    if (!skip || !player || player.paused) return
    const inside = removed.find(range => ms >= range.start_ms && ms < range.end_ms - 50)
    if (inside) player.currentTime = Math.min(inside.end_ms, duration) / 1000
  }

  const start = async () => {
    setError('')
    video.current?.pause()
    // Release the file: Windows cannot replace a video the preview still streams.
    setUrl('')
    try {
      setJob(await studioClient.cutMedia(media.id, removed.map(({ start_ms, end_ms }) => ({ start_ms, end_ms })), mode))
      setPhase('running')
    } catch (cause) {
      setError(errorMessage(cause))
      setPhase('edit')
      setAttempt(value => value + 1)
    }
  }
  const back = () => { setPhase('edit'); setJob(null); setError(''); setAttempt(value => value + 1) }

  if (phase === 'running' || phase === 'finished') {
    const done = job?.state === 'done'
    return <Modal title={`Cắt video · ${media.original_name}`} onClose={onClose}>
      <div className="studio-form studio-cut-status">
        {phase === 'running'
          ? <>
            <p><strong>{job ? modes[job.mode].label : 'Đang cắt'}…</strong> {job?.message}</p>
            <progress max={1} value={job?.progress ?? 0} aria-label="Tiến trình cắt video" />
            <p className="studio-muted">{Math.round((job?.progress ?? 0) * 100)}% · Có thể đóng cửa sổ này, Studio vẫn cắt tiếp. Video giữ nguyên cho tới khi cắt xong.</p>
            <div className="studio-form-actions"><button type="button" className="studio-button" onClick={() => void studioClient.cutCancel().catch(cause => setError(errorMessage(cause)))}><X size={15} />Hủy cắt</button><button type="button" className="studio-button primary" onClick={onClose}>Đóng</button></div>
          </>
          : <>
            {done ? <p className="studio-cut-done"><Check size={18} />{job?.message}</p> : <ErrorNotice message={job?.message || 'Không cắt được video.'} />}
            <div className="studio-form-actions">{!done && <button type="button" className="studio-button" onClick={back}><ArrowLeft size={15} />Quay lại</button>}<button type="button" className="studio-button primary" onClick={onClose}>Xong</button></div>
          </>}
        {error && <ErrorNotice message={error} />}
      </div>
    </Modal>
  }

  return <Modal title={`Cắt video · ${media.original_name}`} onClose={onClose} wide>
    <div className="studio-form studio-marker-editor">
      <div className="studio-marker-stage">
        <div className="studio-marker-video">{url ? <video ref={video} src={url} controls playsInline preload="metadata" onTimeUpdate={event => onTime(event.currentTarget.currentTime * 1000)} onSeeked={event => setNow(event.currentTarget.currentTime * 1000)} onLoadedMetadata={event => { if (Number.isFinite(event.currentTarget.duration)) setDuration(event.currentTarget.duration * 1000) }} /> : <p role="status">Đang mở video…</p>}</div>
        <div className="studio-marker-side">
          <div className="studio-marker-now"><small>Đang xem</small><strong>{clock(now, true)}</strong><span>{pending !== null ? `Bắt đầu bỏ từ ${clock(pending, true)}` : 'Chọn đoạn cần bỏ'}</span></div>
          <button type="button" className="studio-button" disabled={!url} onClick={markStart}><Scissors size={15} />{pending === null ? 'Bắt đầu đoạn bỏ' : 'Chọn lại điểm bắt đầu'}<kbd>[</kbd></button>
          <button type="button" className="studio-button primary" disabled={!url || pending === null} onClick={markEnd}><Scissors size={15} />Kết thúc đoạn bỏ<kbd>]</kbd></button>
          {pending !== null && <button type="button" className="studio-button ghost" onClick={() => setPending(null)}>Bỏ điểm bắt đầu</button>}
          <label className="studio-switch studio-cut-skip"><input type="checkbox" role="switch" checked={skip} onChange={event => setSkip(event.target.checked)} /><span aria-hidden="true" /><small>Xem thử: tự nhảy qua đoạn bỏ</small></label>
          <p className="studio-muted studio-marker-help">Xem tới chỗ cần bỏ, bấm Bắt đầu, xem tới hết đoạn đó rồi bấm Kết thúc. Mốc ghim và overlay tự dời theo sau khi cắt.</p>
        </div>
      </div>
      <div className="studio-marker-track" role="slider" aria-label="Dòng thời gian cắt video" aria-valuemin={0} aria-valuemax={Math.round(length)} aria-valuenow={Math.round(now)} tabIndex={0}
        onClick={event => { const box = event.currentTarget.getBoundingClientRect(); seek((event.clientX - box.left) / box.width * length) }}
        onKeyDown={event => { if (event.key === 'ArrowRight') seek(now + 1000); if (event.key === 'ArrowLeft') seek(now - 1000) }}>
        {removed.map(range => <span key={range.key} className="studio-cut-band" style={{ left: `${range.start_ms / length * 100}%`, width: `${(Math.min(range.end_ms, length) - range.start_ms) / length * 100}%` }} />)}
        {pending !== null && <span className="studio-cut-band pending" style={{ left: `${Math.min(pending, now) / length * 100}%`, width: `${Math.abs(now - pending) / length * 100}%` }} />}
        {markers.map(marker => <i key={marker.id} className={`studio-marker-flag faint ${marker.action === 'PIN_PRODUCT' ? 'pin' : 'unpin'}`} style={{ left: `${marker.at_ms / length * 100}%` }} title={marker.action === 'PIN_PRODUCT' ? `Ghim · ${marker.product_name ?? ''}` : 'Bỏ ghim'} />)}
        <b className="studio-marker-head" style={{ left: `${Math.min(100, now / length * 100)}%` }} />
      </div>
      <div className="studio-marker-scale"><span>00:00</span><span>{clock(length)}</span></div>
      <div className="studio-marker-list">
        <div className="studio-marker-list-head"><strong>{removed.length ? `Bỏ ${removed.length} đoạn · ${clock(removedMs, true)}` : 'Chưa chọn đoạn nào'}</strong><span className="studio-muted">Video còn {clock(Math.max(0, duration - removedMs))}</span></div>
        {[...ranges].sort((a, b) => a.start_ms - b.start_ms).map(range => <CutRow key={range.key} range={range} duration={duration}
          onSeek={() => seek(range.start_ms)} onDelete={() => setRanges(list => list.filter(r => r.key !== range.key))}
          onChange={patch => setRanges(list => list.map(r => r.key === range.key ? { ...r, ...patch } : r))} />)}
      </div>
      {error && <ErrorNotice message={error} />}
      {phase === 'confirm'
        ? <div className="studio-cut-confirm" role="alertdialog" aria-label="Xác nhận cắt video">
          <p><strong>{modes[mode].label}: thay video này bằng bản đã cắt?</strong></p>
          <p className="studio-muted">Bỏ {clock(removedMs, true)}, video còn {clock(Math.max(0, duration - removedMs))}. Không lấy lại được đoạn đã cắt (file gốc trên máy bạn, nếu còn, vẫn nguyên). {media.marker_count || media.overlay_count ? `${media.marker_count} mốc ghim và ${media.overlay_count} overlay sẽ dời theo.` : ''}</p>
          <div className="studio-form-actions"><button type="button" className="studio-button" onClick={() => setPhase('edit')}>Quay lại</button><button type="button" className="studio-button danger-solid" onClick={() => void start()}><Scissors size={15} />{modes[mode].label}</button></div>
        </div>
        : <div className="studio-cut-modes">
          {(Object.keys(modes) as CutMode[]).map(key => <div key={key} className="studio-cut-mode">
            <button type="button" className={`studio-button${key === 'fast' ? ' primary' : ''}`} disabled={!removed.length || !url} onClick={() => { setMode(key); setPhase('confirm') }}><Scissors size={15} />{modes[key].label}</button>
            <small>{modes[key].help}</small>
          </div>)}
        </div>}
    </div>
  </Modal>
}

function CutRow({ range, duration, onSeek, onDelete, onChange }: { range: Range; duration: number; onSeek: () => void; onDelete: () => void; onChange: (patch: Partial<Range>) => void }) {
  return <div className="studio-marker-row">
    <span className="studio-marker-dot studio-cut-dot" />
    <TimeInput label="Bỏ từ" value={range.start_ms} onCommit={value => onChange(value < range.end_ms ? { start_ms: value } : {})} />
    <span className="studio-muted">đến</span>
    <TimeInput label="Bỏ đến" value={range.end_ms} onCommit={value => onChange(value > range.start_ms ? { end_ms: Math.min(value, duration || value) } : {})} />
    <span className="studio-muted studio-grow">{clock(range.end_ms - range.start_ms, true)}</span>
    <button type="button" className="studio-button ghost icon-only" aria-label="Tới đoạn này" title="Tới đoạn này" onClick={onSeek}><CornerDownRight size={15} /></button>
    <button type="button" className="studio-button ghost icon-only danger" aria-label="Giữ lại đoạn này" title="Giữ lại đoạn này (không cắt)" onClick={onDelete}><Trash2 size={15} /></button>
  </div>
}

function TimeInput({ label, value, onCommit }: { label: string; value: number; onCommit: (ms: number) => void }) {
  const [text, setText] = useState(clock(value, true))
  useEffect(() => setText(clock(value, true)), [value])
  const commit = () => { const parsed = parseClock(text); if (parsed === null || parsed === value) setText(clock(value, true)); else onCommit(parsed) }
  return <input aria-label={label} className="studio-marker-time" value={text} onChange={event => setText(event.target.value)} onBlur={commit} onKeyDown={event => { if (event.key === 'Enter') commit() }} />
}
