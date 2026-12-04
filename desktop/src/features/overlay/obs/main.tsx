import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import ObsOverlayApp from './ObsOverlayApp'
import StillOverlayApp from './StillOverlayApp'

// `?still=<revision>`: the Studio phone output takes each overlay of that revision as a picture (StillOverlayApp).
const still = new URLSearchParams(location.search).has('still')
createRoot(document.getElementById('root')!).render(<StrictMode>{still ? <StillOverlayApp/> : <ObsOverlayApp/>}</StrictMode>)
