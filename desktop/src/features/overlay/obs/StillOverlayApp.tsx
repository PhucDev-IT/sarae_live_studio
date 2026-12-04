import { useEffect, useState } from 'react'
import OverlayRenderer from '../OverlayRenderer'
import type { OverlayScene } from '../overlayModel'
import { preload, sceneImages } from './ObsOverlayApp'

/**
 * The renderer page in still mode (`/overlay/?t=…&still=<revision>#<index>`), opened by Studio in a headless browser
 * when the LIVE plays on an Android phone (agent-core/src/sarae_agent/phone/overlay.py): it draws overlay `<index>` of
 * that revision fully shown, with no animation, on the transparent 1080×1920 page, and Studio saves it as a PNG.
 *
 * Handshake: `<html data-still>` is set to the index once that overlay is drawn with its images decoded and the fonts
 * loaded ("failed" when the scene cannot be read). Studio changes the hash to draw the next overlay of the revision.
 */
const params = new URLSearchParams(location.search)
const token = params.get('t') ?? ''
const revision = params.get('still') ?? ''
const indexOfHash = () => Number.parseInt(location.hash.slice(1), 10) || 0
const mark = (value:string) => {document.documentElement.dataset.still = value}

export default function StillOverlayApp(){
  const [scene,setScene] = useState<OverlayScene|null>(null)
  const [index,setIndex] = useState(indexOfHash)

  useEffect(()=>{
    const changed = () => {mark('');setIndex(indexOfHash())}
    window.addEventListener('hashchange', changed)
    return ()=>window.removeEventListener('hashchange', changed)
  },[])

  useEffect(()=>{
    void (async ()=>{
      try {
        const response = await fetch(`scene?t=${encodeURIComponent(token)}&revision=${encodeURIComponent(revision)}`, {cache:'no-store'})
        if (!response.ok) throw new Error(`scene HTTP ${response.status}`)
        const loaded = await response.json() as OverlayScene
        const missing = await preload(sceneImages(loaded, location.origin))
        document.documentElement.dataset.missing = missing.join(' ')
        setScene(loaded)
      } catch (error) {
        document.documentElement.dataset.error = String(error)
        mark('failed')
      }
    })()
  },[])

  useEffect(()=>{
    if (!scene) return
    let alive = true
    // After React has drawn this overlay: its images decoded, then two frames so the page is painted.
    requestAnimationFrame(()=>{
      const images = [...document.querySelectorAll('img')].map(img=>img.decode().catch(()=>undefined))
      void Promise.all(images).then(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>{if (alive) mark(String(index))})))
    })
    return ()=>{alive = false}
  },[scene, index])

  if (!scene) return null
  return <div style={{position:'fixed', inset:0, background:'transparent'}}>
    <OverlayRenderer scene={scene} mediaId={null} positionMs={0} only={index} apiBase={location.origin} animate={false}/>
  </div>
}
