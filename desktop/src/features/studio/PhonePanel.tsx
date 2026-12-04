import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { AlertTriangle, Lock, QrCode as QrIcon, RefreshCw, Smartphone, Trash2, Wifi } from 'lucide-react'
import { studioClient, type PhoneDevice, type PhoneInvite, type PhoneStatus } from '../../services/studio'
import { countdown, healthLabel, lastSeenLabel, linkAddress, secondsLeft, statusError } from './phoneLink'
import { QrCode } from './QrCode'
import { EmptyState, ErrorNotice, Modal, errorMessage } from './ui'

const POLL_MS = 3000

/** Điện thoại: the Studio Link server, pairing Android Live Studio phones, and the paired list. */
export function PhonePanel({ disabled, visible, onNotice }: { disabled: boolean; visible: boolean; onNotice: (message: string) => void }) {
  const [status, setStatus] = useState<PhoneStatus | null>(null)
  const [name, setName] = useState('')
  const [port, setPort] = useState('')
  const [busy, setBusy] = useState<'' | 'toggle' | 'save' | 'revoke'>('')
  const [error, setError] = useState('')
  const [inviting, setInviting] = useState(false)
  const [revoking, setRevoking] = useState<PhoneDevice | null>(null)
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const apply = useCallback((next: PhoneStatus, resetForm = false) => {
    setStatus(next)
    if (resetForm) { setName(next.name); setPort(String(next.port)) }
  }, [])
  const filled = useRef(false)  // the form takes the saved values once, then keeps what the operator types
  const load = useCallback(async () => {
    try {
      const next = await studioClient.phoneStatus()
      if (mounted.current) { apply(next, !filled.current); filled.current = true }
    } catch (cause) { if (mounted.current) setError(errorMessage(cause)) }
  }, [apply])
  useEffect(() => {
    if (!visible || disabled) return
    void load()
    const timer = window.setInterval(() => void load(), POLL_MS)
    return () => window.clearInterval(timer)
  }, [visible, disabled, load])

  const configure = async (key: 'toggle' | 'save', input: Partial<Pick<PhoneStatus, 'enabled' | 'name' | 'port'>>, message: string) => {
    if (busy) return
    setBusy(key)
    setError('')
    try { const next = await studioClient.phoneConfigure(input); if (mounted.current) { apply(next, true); onNotice(message) } }
    catch (cause) { if (mounted.current) setError(errorMessage(cause)) }
    finally { if (mounted.current) setBusy('') }
  }
  const save = (event: FormEvent) => {
    event.preventDefault()
    void configure('save', { name: name.trim(), port: Number(port) }, 'Đã lưu cài đặt máy chủ điện thoại.')
  }
  const revoke = async (device: PhoneDevice) => {
    if (busy) return
    setBusy('revoke')
    setError('')
    try {
      const next = await studioClient.phoneRevoke(device.device_id)
      if (mounted.current) { apply(next); setRevoking(null); onNotice(`Đã thu hồi “${device.name}”. Muốn dùng lại thì ghép lại bằng mã QR mới.`) }
    } catch (cause) { if (mounted.current) setError(errorMessage(cause)) }
    finally { if (mounted.current) setBusy('') }
  }

  const portNumber = Number(port)
  const formValid = !!name.trim() && name.trim().length <= 80 && Number.isInteger(portNumber) && portNumber >= 1024 && portNumber <= 65535
  const dirty = !!status && (name.trim() !== status.name || portNumber !== status.port)
  const serverError = statusError(status?.error)
  const address = linkAddress(status?.link_url)
  const devices = status?.devices ?? []
  const online = devices.filter(device => device.online).length
  return <>
    <div className="studio-page-heading"><div><h1>Điện thoại</h1><p>Phát LIVE trên điện thoại cài Android Live Studio: điện thoại tự phát video và giọng đọc, Studio điều khiển qua mạng Wi-Fi.</p></div>
      <button className="studio-button primary" disabled={disabled || !status?.running} title={status?.running ? undefined : 'Bật máy chủ điện thoại trước'} onClick={() => setInviting(true)}><QrIcon size={16} />Ghép điện thoại</button></div>
    <div className="studio-phone-layout">
      <section className="studio-card">
        <header className="studio-card-heading"><Wifi size={19} /><div><h2>Máy chủ điện thoại</h2><p>Điện thoại kết nối vào máy này để nhận video và lệnh phát.</p></div></header>
        {!status ? <div className="studio-empty" role="status">{error ? <ErrorNotice message={error} /> : 'Đang đọc trạng thái…'}</div> : <form className="studio-form" onSubmit={save}>
          <label className="studio-switch studio-switch-field"><input type="checkbox" role="switch" checked={status.enabled} disabled={disabled || !!busy} onChange={event => void configure('toggle', { enabled: event.target.checked }, event.target.checked ? 'Đã bật máy chủ điện thoại.' : 'Đã tắt máy chủ điện thoại.')} /><span aria-hidden="true" /><small>{busy === 'toggle' ? 'Đang đổi…' : 'Bật máy chủ cho điện thoại'}</small></label>
          <div className={`studio-obs-state ${status.running ? 'ok' : 'off'}`}><Smartphone size={20} /><div className="studio-grow">
            <strong>{status.running ? 'Đang chạy' : status.enabled ? 'Chưa chạy được' : 'Đang tắt'}</strong>
            <span>{status.running ? `Địa chỉ: ${address || status.link_url} · ${online}/${devices.length} điện thoại đang kết nối` : status.enabled ? (serverError || 'Đang khởi động…') : 'Bật lên để ghép và phát qua điện thoại.'}</span>
          </div></div>
          {status.running && serverError && <ErrorNotice message={serverError} />}
          <div className="studio-form-row">
            <label className="studio-field">Tên máy chủ (hiện trên điện thoại)<input value={name} maxLength={80} disabled={disabled || !!busy} onChange={event => setName(event.target.value)} /></label>
            <label className="studio-field narrow">Cổng<input type="number" min={1024} max={65535} value={port} disabled={disabled || !!busy} onChange={event => setPort(event.target.value)} /></label>
          </div>
          <div className="studio-callout"><Wifi size={16} /><span>Điện thoại và máy tính phải dùng chung mạng Wi-Fi. Lần đầu bật, Windows có thể hỏi cho phép cổng {status.port} qua tường lửa: chọn Cho phép (mạng riêng).</span></div>
          {status.voice_output !== 'phone' && <p className="studio-muted">Để phát LIVE qua điện thoại: vào Phiên LIVE → Cách phát LIVE → chọn Điện thoại.</p>}
          {error && <ErrorNotice message={error} />}
          <div className="studio-form-actions"><button className="studio-button primary" disabled={disabled || !!busy || !dirty || !formValid}>{busy === 'save' ? 'Đang lưu…' : 'Lưu cài đặt'}</button></div>
        </form>}
      </section>
      <section className="studio-card">
        <header className="studio-card-heading"><Smartphone size={19} /><div><h2>Điện thoại đã ghép</h2><p>Trạng thái tự cập nhật vài giây một lần.</p></div></header>
        {!status ? null : devices.length === 0 ? <EmptyState icon={<Smartphone size={24} />} title="Chưa ghép điện thoại nào" description="Bấm Ghép điện thoại rồi quét mã QR bằng Android Live Studio." />
          : <div className="studio-table-wrap"><table className="studio-table studio-phone-table">
            <thead><tr><th>Tên</th><th>Kết nối</th><th>Tình trạng</th><th>Lần cuối thấy</th><th aria-label="Thao tác" /></tr></thead>
            <tbody>{devices.map(device => {
              const [health, tone] = healthLabel(device.health)
              return <tr key={device.device_id}>
                <td><strong>{device.name}</strong><p className="studio-muted">Android Live Studio {device.app_version}</p></td>
                <td><span className={`studio-tag ${device.online ? 'success' : 'neutral'}`}>{device.online ? 'Đang kết nối' : 'Mất kết nối'}</span>{device.control_locked && <p className="studio-phone-lock"><Lock size={12} />Người cầm máy đang tự điều khiển{device.lock_reason ? ` (${device.lock_reason})` : ''}</p>}</td>
                <td>{device.online ? <span className={`studio-tag ${tone}`}>{health}</span> : <span className="studio-muted">—</span>}</td>
                <td className="studio-muted">{device.online ? 'đang kết nối' : lastSeenLabel(device.last_seen_at)}</td>
                <td><div className="studio-actions"><button className="studio-button ghost danger" disabled={disabled || !!busy} onClick={() => { setError(''); setRevoking(device) }}><Trash2 size={15} />Thu hồi</button></div></td>
              </tr>
            })}</tbody>
          </table></div>}
      </section>
    </div>
    {inviting && <InviteDialog knownIds={devices.map(device => device.device_id)} devices={devices} onPaired={device => { setInviting(false); onNotice(`Đã ghép “${device.name}”.`) }} onClose={() => setInviting(false)} />}
    {revoking && <Modal title="Thu hồi điện thoại này?" onClose={() => { if (!busy) setRevoking(null) }}><div className="studio-form">
      <p><strong>{revoking.name}</strong> sẽ ngắt kết nối ngay và không nhận lệnh phát từ Studio nữa.</p>
      <p className="studio-muted">Muốn dùng lại thì phải ghép lại bằng mã QR mới.</p>
      {error && <ErrorNotice message={error} />}
      <div className="studio-form-actions"><button className="studio-button" disabled={busy === 'revoke'} onClick={() => setRevoking(null)}>Giữ lại</button><button className="studio-button danger-solid" disabled={disabled || busy === 'revoke'} onClick={() => void revoke(revoking)}>{busy === 'revoke' ? 'Đang thu hồi…' : 'Thu hồi'}</button></div>
    </div></Modal>}
  </>
}

function InviteDialog({ knownIds, devices, onPaired, onClose }: { knownIds: string[]; devices: PhoneDevice[]; onPaired: (device: PhoneDevice) => void; onClose: () => void }) {
  const known = useRef(new Set(knownIds))
  const [invite, setInvite] = useState<PhoneInvite | null>(null)
  const [failed, setFailed] = useState('')
  const [left, setLeft] = useState(0)
  const create = useCallback(async () => {
    setFailed('')
    setInvite(null)
    try { const next = await studioClient.phoneInvite(); setInvite(next); setLeft(secondsLeft(next.expires_at)) }
    catch (cause) { setFailed(errorMessage(cause)) }
  }, [])
  useEffect(() => { void create() }, [create])
  useEffect(() => {
    if (!invite) return
    const timer = window.setInterval(() => setLeft(secondsLeft(invite.expires_at)), 1000)
    return () => window.clearInterval(timer)
  }, [invite])
  useEffect(() => {
    const fresh = devices.find(device => !known.current.has(device.device_id))
    if (fresh) onPaired(fresh)
  }, [devices, onPaired])
  const expired = invite !== null && left <= 0
  return <Modal title="Ghép điện thoại" onClose={onClose}><div className="studio-form">
    <p className="studio-muted">Trên điện thoại, mở Android Live Studio → thêm máy chủ → quét mã này. Điện thoại cần chung Wi-Fi với máy này.</p>
    {failed && <ErrorNotice message={failed} />}
    {!invite && !failed && <p role="status">Đang tạo mã…</p>}
    {invite && <div className="studio-phone-invite">
      <div className={expired ? 'studio-qr-old' : ''}><QrCode text={invite.qr} label="Mã QR để ghép điện thoại" /></div>
      <div>
        <p className="studio-muted">Hoặc nhập mã trên điện thoại:</p>
        <p className="studio-phone-code">{invite.code}</p>
        {expired ? <p className="studio-phone-expired"><AlertTriangle size={14} />Mã đã hết hạn. Tạo mã mới để ghép.</p> : <p className="studio-muted">Mã dùng một lần, còn {countdown(left)}.</p>}
      </div>
    </div>}
    <div className="studio-form-actions"><button className="studio-button" onClick={onClose}>Đóng</button>{(expired || failed) && <button className="studio-button primary" onClick={() => void create()}><RefreshCw size={15} />Tạo mã mới</button>}</div>
  </div></Modal>
}
