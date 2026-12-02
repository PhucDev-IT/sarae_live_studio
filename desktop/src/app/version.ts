// Read from desktop/package.json so a release bump cannot forget the interface (it stayed '0.3.0' for 0.3.x-0.4.x).
// Keep package.json in step with src-tauri/tauri.conf.json and agent-core sarae_agent.__version__.
import { version } from '../../package.json'

export const APP_VERSION: string = version
