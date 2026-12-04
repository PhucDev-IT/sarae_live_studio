import { useEffect, useState } from 'react'
import { AlertTriangle, Camera, Smartphone, Volume2 } from 'lucide-react'
import { studioClient, type AudioOutput, type ObsStatus, type PhoneStatus } from '../../services/studio'
import { linkAddress } from './phoneLink'
import { ErrorNotice, errorMessage } from './ui'

const modeHints: Record<AudioOutput['voice_output'], string> = {
  obs: 'OBS phát video và giọng đọc; Studio điều khiển Media Source trong OBS.',
  device: 'Studio tự phát video ra camera ảo dọc 9:16 (nhẹ hơn OBS nhiều); tiếng video và giọng đọc đi qua VB-CABLE; ghim đúng mốc như khi dùng OBS.',
  phone: 'Điện thoại cài Android Live Studio tự phát video và giọng đọc, rồi LIVE từ điện thoại; máy tính không cần OBS hay camera ảo. Ghép điện thoại ở trang Điện thoại.',
}

/** The phone output: whether the server is on and a paired phone is online, polled while this is shown. */
function PhoneModeFields() {
  const [phone, setPhone] = useState<PhoneStatus | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    const load = () => studioClient.phoneStatus().then(next => { if (alive) { setPhone(next); setError('') } }).catch(cause => { if (alive) setError(errorMessage(cause)) })
    void load()
    const timer = window.setInterval(() => void load(), 3000)
    return () => { alive = false; window.clearInterval(timer) }
  }, [])
  if (error) return <ErrorNotice message={error} />
  if (!phone) return <p className="studio-muted">Đang đọc trạng thái điện thoại…</p>
  const online = phone.devices.filter(device => device.online)
  if (!phone.enabled) return <div className="studio-callout warning"><AlertTriangle size={16} /><span>Máy chủ điện thoại đang tắt. Bật ở trang Điện thoại rồi ghép điện thoại trước khi chọn cách phát này.</span></div>
  if (!online.length) return <div className="studio-callout warning"><AlertTriangle size={16} /><span>Chưa có điện thoại nào đang kết nối. Mở Android Live Studio trên điện thoại (chung Wi-Fi với máy này), hoặc ghép điện thoại ở trang Điện thoại.</span></div>
  return <div className="studio-callout"><Smartphone size={16} /><span>{online.length === 1 ? `Đang kết nối: “${online[0].name}”` : `${online.length} điện thoại đang kết nối: ${online.map(device => device.name).join(', ')}`}{phone.link_url ? ` · ${linkAddress(phone.link_url)}` : ''}.</span></div>
}

/** How the LIVE plays: OBS, no OBS (Studio plays the video to a virtual camera, video sound and voice through VB-CABLE), or an Android Live Studio phone. */
export function LiveModeFields({ audio, camera, driver, installing, onInstallDriver, disabled, onChange, onError }: { audio: AudioOutput; camera?: ObsStatus['camera']; driver?: ObsStatus['camera_driver']; installing?: boolean; onInstallDriver?: () => void; disabled: boolean; onChange: (next: AudioOutput) => void; onError: (message: string) => void }) {
  const [testing, setTesting] = useState(false)
  const choose = (mode: AudioOutput['voice_output']) => onChange({ ...audio, voice_output: mode, device: mode === 'device' && !audio.device ? audio.cable_device ?? '' : audio.device })
  const test = async () => {
    setTesting(true)
    onError('')
    try { const next = await studioClient.audioTest(audio.device, audio.monitor_device); onChange({ ...next, voice_output: audio.voice_output, device: audio.device, monitor_device: audio.monitor_device, camera_size: audio.camera_size }) }
    catch (cause) { onError(errorMessage(cause)) }
    finally { setTesting(false) }
  }
  const size = audio.camera_size === '1080p' ? '1080×1920' : '720×1280'
  const options = (selected: string) => (audio.devices.includes(selected) || !selected ? audio.devices : [...audio.devices, selected])
    .map(name => <option key={name} value={name}>{name}{audio.devices.includes(name) ? '' : ' · không thấy'}</option>)
  return <>
    <div className="studio-segmented wide" role="radiogroup" aria-label="Cách phát LIVE">
      <button type="button" role="radio" aria-checked={audio.voice_output === 'obs'} className={audio.voice_output === 'obs' ? 'active' : ''} disabled={disabled} onClick={() => choose('obs')}>Dùng OBS</button>
      <button type="button" role="radio" aria-checked={audio.voice_output === 'device'} className={audio.voice_output === 'device' ? 'active' : ''} disabled={disabled} onClick={() => choose('device')}>Camera ảo, không OBS (máy yếu)</button>
      <button type="button" role="radio" aria-checked={audio.voice_output === 'phone'} className={audio.voice_output === 'phone' ? 'active' : ''} disabled={disabled} onClick={() => choose('phone')}>Điện thoại (Android Live Studio)</button>
    </div>
    <p className="studio-field-hint left">{modeHints[audio.voice_output]}</p>
    {audio.voice_output === 'phone' && <PhoneModeFields />}
    {audio.voice_output === 'device' && <>
      <div className="studio-form-row">
        <label className="studio-field">Phát tiếng video + giọng ra<select value={audio.device} disabled={disabled} onChange={event => onChange({ ...audio, device: event.target.value })}>
          <option value="">Loa mặc định của Windows</option>{options(audio.device)}
        </select></label>
        <label className="studio-field">Nghe kiểm tra (tùy chọn)<select value={audio.monitor_device} disabled={disabled} onChange={event => onChange({ ...audio, monitor_device: event.target.value })}>
          <option value="">Không</option>{options(audio.monitor_device)}
        </select></label>
      </div>
      <div className="studio-form-row">
        <label className="studio-field">Chất lượng camera<select value={audio.camera_size} disabled={disabled} onChange={event => onChange({ ...audio, camera_size: event.target.value as AudioOutput['camera_size'] })}>
          <option value="720p">720p · 720×1280 (nhẹ, máy 8GB)</option>
          <option value="1080p">1080p · 1080×1920 (nét hơn, tốn CPU/RAM hơn)</option>
        </select></label>
      </div>
      {camera && !('kind' in camera) && camera.state === 'ready' && <div className="studio-callout"><Camera size={16} /><span>Camera ảo sẵn sàng: “{camera.camera}”{camera.width ? ` · ${camera.width}×${camera.height}` : ''}.</span></div>}
      {driver && !driver.installed && <div className="studio-callout warning"><AlertTriangle size={16} /><span>{driver.can_install ? 'Máy chưa có driver camera ảo. Bấm Cài driver camera ảo rồi chọn Yes khi Windows hỏi quyền admin (chỉ một lần, không cần cài OBS).' : 'Máy chưa có driver camera ảo và bộ cài này không kèm driver. Cài lại Sarae Live Studio bản mới.'}</span></div>}
      {driver && !driver.installed && driver.can_install && onInstallDriver && <div><button type="button" className="studio-button primary" disabled={disabled || installing} onClick={onInstallDriver}><Camera size={15} />{installing ? 'Đang chờ Windows…' : 'Cài driver camera ảo'}</button></div>}
      {camera && camera.state !== 'ready' && camera.error && driver?.installed !== false && <div className="studio-callout warning"><AlertTriangle size={16} /><span>{camera.error}</span></div>}
      {!audio.cable_device && <div className="studio-callout warning"><AlertTriangle size={16} /><span>Chưa thấy VB-CABLE (“CABLE Input”). Cài VB-CABLE, khởi động lại máy rồi mở lại cài đặt này.</span></div>}
      {audio.error && <ErrorNotice message={audio.error} />}
      <p className="studio-muted">Trong TikTok LIVE Studio: thêm nguồn Camera, chọn “OBS Virtual Camera” ({size}), chọn micro “CABLE Output”, tắt âm thanh máy tính. Không cần mở OBS. Bấm Phát phiên ở đây là video lên camera.</p>
      <div><button type="button" className="studio-button" disabled={disabled || testing} onClick={() => void test()}><Volume2 size={15} />{testing ? 'Đang phát thử…' : 'Phát thử giọng'}</button></div>
    </>}
  </>
}
