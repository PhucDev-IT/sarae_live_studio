import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mergeProductInformation, productExportData } from '../src/features/studio/productInformation.ts'

const empty = () => ({ sizes: [], colors: [], material: '', shipping: '', notes: '', extras: {} })
const size = (weight_min = null, weight_max = null) => ({ size: 'M', weight_min, weight_max, height_min: null, height_max: null, note: '' })

test('fills blank chart cells after reading TikTok size names, preserves filled cells and source objects', () => {
  const current = { ...empty(), sizes: [size(46)], material: 'Cotton đã kiểm tra', extras: { form: 'rộng', bao_quan: '' } }
  const incoming = { ...empty(), sizes: [{ ...size(45, 55), note: 'Theo ảnh bảng size' }], material: 'Linen', colors: ['Trắng'], extras: { form: 'ôm', bao_quan: 'Giặt tay' } }
  const result = mergeProductInformation('Đã viết', current, 'AI mới', incoming, false)
  assert.equal(result.description, 'Đã viết')
  assert.equal(result.facts.material, 'Cotton đã kiểm tra')
  assert.deepEqual(result.facts.sizes[0], { ...size(46, 55), note: 'Theo ảnh bảng size' })
  assert.deepEqual(result.facts.extras, { form: 'rộng', bao_quan: 'Giặt tay' })
  assert.equal(current.sizes[0].weight_max, null)
  assert.deepEqual(incoming.colors, ['Trắng'])
})

test('conflicting ranges remain unchanged and report the conflict', () => {
  const result = mergeProductInformation('', { ...empty(), sizes: [size(60)] }, '', { ...empty(), sizes: [size(45, 55)] }, false)
  assert.deepEqual(result.facts.sizes[0], size(60))
  assert.equal(result.warnings.length, 1)
})

test('replace mode applies supplied facts and does not clear unrelated fields', () => {
  const result = mergeProductInformation('Cũ', { ...empty(), sizes: [size(60)], material: 'Cotton', shipping: '3 ngày' }, 'Mới', { ...empty(), sizes: [size(45, 55)], material: 'Linen' }, true)
  assert.equal(result.description, 'Mới')
  assert.equal(result.facts.material, 'Linen')
  assert.equal(result.facts.shipping, '3 ngày')
  assert.deepEqual(result.facts.sizes[0], size(45, 55))
})

test('export round trips Vietnamese data and omits local session thumbnail tokens', () => {
  const product = { id: 'one', name: 'Áo trắng', description: 'Cotton mềm', facts: empty(), thumbnail_url: 'http://127.0.0.1/studio/thumbnails/one?token=SECRET', tiktok_product_id: '1234567890123456789' }
  const data = JSON.stringify(productExportData([product], { draft: true, detail: { colors: ['Trắng'] } }))
  assert.equal(data.includes('SECRET'), false)
  const parsed = JSON.parse(data)
  assert.equal(parsed.products[0].name, 'Áo trắng')
  assert.equal(parsed.products[0].tiktok_product_id, '1234567890123456789')
  assert.equal(parsed.draft, true)
  assert.deepEqual(parsed.detail.colors, ['Trắng'])
})


test('fills waist/bust ranges; a fill-only merge never switches how the product picks its size', () => {
  const incoming = { ...empty(), size_by: 'waist', sizes: [{ ...size(), waist_min: 64, waist_max: 70, bust_min: 80, bust_max: 88 }] }
  const result = mergeProductInformation('', { ...empty(), sizes: [size()] }, '', incoming, false)
  assert.equal(result.facts.size_by, undefined)
  assert.equal(result.facts.sizes[0].waist_min, 64)
  assert.equal(result.facts.sizes[0].bust_max, 88)
  assert.equal(result.warnings.length, 1)
  const conflict = mergeProductInformation('', { ...empty(), sizes: [{ ...size(), waist_min: 75 }] }, '', incoming, false)
  assert.equal(conflict.facts.size_by, undefined)
  assert.equal(conflict.facts.sizes[0].waist_min, 75)
  assert.equal(conflict.facts.sizes[0].waist_max, undefined)
  assert.equal(conflict.warnings.length, 2)
})

test('a product saved as sized by the weight (size_by not stored) stays so after a reload and a fill', () => {
  // the core stores size_by only for the waist: a saved weight product comes back without it
  const saved = { ...empty(), sizes: [{ ...size(45, 55), waist_min: 64, waist_max: 70 }] }
  const reloaded = structuredClone(saved)
  const result = mergeProductInformation('', reloaded, '', { ...empty(), size_by: 'waist', sizes: [{ ...size(), waist_min: 64, waist_max: 70 }] }, false)
  assert.equal(result.facts.size_by, undefined)
  const explicit = mergeProductInformation('', { ...empty(), size_by: 'weight', sizes: saved.sizes }, '', { ...empty(), size_by: 'waist' }, false)
  assert.equal(explicit.facts.size_by, 'weight')
})

test('an explicit replace switches to the waist only when every size has one (one end is enough)', () => {
  const rows = [{ ...size(), size: 'S', waist_max: 69 }, { ...size(), waist_min: 70, waist_max: 76 }]
  const result = mergeProductInformation('', { ...empty(), sizes: [size(45, 55)] }, '', { ...empty(), size_by: 'waist', sizes: rows }, true)
  assert.equal(result.facts.size_by, 'waist')
  assert.deepEqual(result.warnings, [])
  const missing = mergeProductInformation('', { ...empty(), sizes: [size(45, 55)] }, '', { ...empty(), size_by: 'waist', sizes: [size(45, 55)] }, true)
  assert.equal(missing.facts.size_by, undefined)
  assert.equal(missing.warnings.length, 1)
  // a waist product whose chart is replaced by one without the waist keeps its choice and is told to fix the chart
  const kept = mergeProductInformation('', { ...empty(), size_by: 'waist', sizes: rows }, '', { ...empty(), sizes: [size(45, 55)] }, true)
  assert.equal(kept.facts.size_by, 'waist')
  assert.equal(kept.warnings.length, 1)
})

test('export keeps per-product Q&A and merging AI facts leaves it to the caller', () => {
  const qa = [{ keywords: ['chất vải', 'nóng không'], answer: 'Dạ vải cotton thoáng mát nha.' }]
  const product = { id: 'two', name: 'Áo thun', description: '', facts: empty(), qa, thumbnail_url: null }
  const parsed = JSON.parse(JSON.stringify(productExportData([product])))
  assert.deepEqual(parsed.products[0].qa, qa)
  const merged = mergeProductInformation('', empty(), 'Mới', { ...empty(), material: 'Cotton' }, false)
  assert.deepEqual(Object.keys(merged).sort(), ['description', 'facts', 'warnings'])
})

test('import reads this product from an export file or a plain file, and refuses another TikTok product', async () => {
  const { productImportData } = await import('../src/features/studio/productInformation.ts')
  const target = { id: 'p1', tiktok_product_id: '173' }
  const qa = [{ keywords: ['chất gì', 'vải gì'], answer: 'Nỉ hai da.' }]
  const exported = { schema: 'sarae.product-information', products: [{ id: 'p0', tiktok_product_id: '9', description: 'khác' }, { id: 'p1', tiktok_product_id: '173', description: 'Set nỉ', facts: { ...empty(), sizes: [size(49, 56)], extras: { form: 'rộng', bad: 3 } }, qa }] }
  const fromExport = productImportData(exported, target)
  assert.equal(fromExport.description, 'Set nỉ')
  assert.deepEqual(fromExport.facts.sizes, [size(49, 56)])
  assert.deepEqual(fromExport.facts.extras, { form: 'rộng' })
  assert.deepEqual(fromExport.qa, qa)
  const plain = productImportData({ tiktok_product_id: '173', description: 'Mô tả', facts: { colors: ['nâu', 2] }, qa }, target)
  assert.deepEqual(plain.facts, { ...empty(), colors: ['nâu'] })
  const waist = productImportData({ facts: { size_by: 'waist', sizes: [{ size: 'S', note: '', weight_min: 40, waist_max: 66, bust_min: 'x' }] } }, target)
  assert.equal(waist.facts.size_by, 'waist')
  assert.deepEqual(waist.facts.sizes, [{ size: 'S', note: '', weight_min: 40, weight_max: null, height_min: null, height_max: null, waist_max: 66 }])
  const qaOnly = productImportData({ product: 'Set', qa }, target)
  assert.deepEqual(qaOnly, { qa }, 'a Q&A-only file leaves the description and the size chart alone')
  assert.throws(() => productImportData({ tiktok_product_id: '999', description: 'x' }, target), /TikTok khác/)
  assert.throws(() => productImportData({ products: [{ id: 'a' }, { id: 'b' }] }, target), /không có sản phẩm này/)
  assert.throws(() => productImportData([], target), /không phải thông tin sản phẩm/)
})
