import { useState } from 'react'
import { AlertTriangle, Volume2 } from 'lucide-react'
import { studioClient, type AudioOutput } from '../../services/studio'
import { ErrorNotice, errorMessage } from './ui'

/** How the LIVE plays: OBS, or TikTok LIVE Studio without OBS (voice through VB-CABLE, Studio counts the seconds). */
export function LiveModeFields({ audio, disabled, onChange, onError }: { audio: AudioOutput; disabled: boolean; onChange: (next: AudioOutput) => void; onError: (message: string) => void }) {
  const [testing, setTesting] = useState(false)
  const choose = (mode: AudioOutput['voice_output']) => onChange({ ...audio, voice_output: mode, device: mode === 'device' && !audio.device ? audio.cable_device ?? '' : audio.device })
  const test = async () => {
    setTesting(true)
    onError('')
    try { const next = await studioClient.audioTest(audio.device, audio.monitor_device); onChange({ ...next, voice_output: audio.voice_output, device: audio.device, monitor_device: audio.monitor_device }) }
    catch (cause) { onError(errorMessage(cause)) }
    finally { setTesting(false) }
  }
  const options = (selected: string) => (audio.devices.includes(selected) || !selected ? audio.devices : [...audio.devices, selected])
    .map(name => <option key={name} value={name}>{name}{audio.devices.includes(name) ? '' : ' · không thấy'}</option>)
  return <>
    <div className="studio-segmented wide" role="radiogroup" aria-label="Cách phát LIVE">
      <button type="button" role="radio" aria-checked={audio.voice_output === 'obs'} className={audio.voice_output === 'obs' ? 'active' : ''} disabled={disabled} onClick={() => choose('obs')}>Dùng OBS</button>
      <button type="button" role="radio" aria-checked={audio.voice_output === 'device'} className={audio.voice_output === 'device' ? 'active' : ''} disabled={disabled} onClick={() => choose('device')}>Không dùng OBS (máy yếu)</button>
    </div>
    <p className="studio-field-hint left">{audio.voice_output === 'obs' ? 'OBS phát video và giọng đọc; Studio điều khiển Media Source trong OBS.' : 'TikTok LIVE Studio tự phát video; giọng đọc đi qua VB-CABLE; Studio tự đếm giây để ghim.'}</p>
    {audio.voice_output === 'device' && <>
      <div className="studio-form-row">
        <label className="studio-field">Phát giọng ra<select value={audio.device} disabled={disabled} onChange={event => onChange({ ...audio, device: event.target.value })}>
          <option value="">Loa mặc định của Windows</option>{options(audio.device)}
        </select></label>
        <label className="studio-field">Nghe kiểm tra (tùy chọn)<select value={audio.monitor_device} disabled={disabled} onChange={event => onChange({ ...audio, monitor_device: event.target.value })}>
          <option value="">Không</option>{options(audio.monitor_device)}
        </select></label>
      </div>
      {!audio.cable_device && <div className="studio-callout warning"><AlertTriangle size={16} /><span>Chưa thấy VB-CABLE (“CABLE Input”). Cài VB-CABLE, khởi động lại máy rồi mở lại cài đặt này.</span></div>}
      {audio.error && <ErrorNotice message={audio.error} />}
      <p className="studio-muted">Trong TikTok LIVE Studio: thêm video của phiên làm nguồn Video (lặp lại), chọn micro “CABLE Output”, tắt âm thanh máy tính. Bấm Phát phiên ở đây cùng lúc video bắt đầu trên TikTok: Studio tự đếm giây để ghim đúng mốc.</p>
      <div><button type="button" className="studio-button" disabled={disabled || testing} onClick={() => void test()}><Volume2 size={15} />{testing ? 'Đang phát thử…' : 'Phát thử giọng'}</button></div>
    </>}
  </>
}
