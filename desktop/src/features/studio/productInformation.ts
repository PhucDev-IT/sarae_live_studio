import type { Product, ProductFacts, ShopQA, SizeRow } from '../../services/studio'

/** Sizing by the waist needs a waist on every row; one end is enough ("eo dưới 70" is S). Mirrors the core validator. */
export const hasWaistEverywhere = (sizes: SizeRow[]) => sizes.length > 0 && sizes.every(row => row.waist_min != null || row.waist_max != null)

/** Fill individual blank size-chart cells too, after TikTok supplied just size names. */
export function mergeProductInformation(description: string, facts: ProductFacts, nextDescription: string, next: ProductFacts, replace: boolean) {
  const merged = structuredClone(facts)
  const warnings: string[] = []
  if (next.sizes.length) {
    if (replace || !merged.sizes.length) merged.sizes = structuredClone(next.sizes)
    else {
      for (const row of merged.sizes) {
        const candidate = next.sizes.find(item => item.size.trim().toLocaleUpperCase('vi') === row.size.trim().toLocaleUpperCase('vi'))
        if (!candidate) continue
        const previous = { ...row }
        for (const key of ['weight_min', 'weight_max', 'height_min', 'height_max', 'waist_min', 'waist_max', 'bust_min', 'bust_max'] as const) {
          if (row[key] == null && candidate[key] != null) row[key] = candidate[key]
        }
        if (!row.note.trim()) row.note = candidate.note
        for (const [min, max] of [['weight_min', 'weight_max'], ['height_min', 'height_max'], ['waist_min', 'waist_max'], ['bust_min', 'bust_max']] as const) {
          if (row[min] != null && row[max] != null && row[min]! > row[max]!) {
            const previousMin = previous[min], previousMax = previous[max]
            if (previousMin === undefined) delete row[min]; else row[min] = previousMin
            if (previousMax === undefined) delete row[max]; else row[max] = previousMax
            warnings.push(`Size ${row.size}: dữ kiện mới mâu thuẫn với khoảng đã nhập; giữ dữ liệu hiện tại.`)
          }
        }
      }
    }
  }
  // How the product picks its size is the shop's choice, and "weight" is never stored: a missing size_by may be a choice
  // already saved. A fill-only merge never switches it; an explicit replace switches to the waist when the source says so
  // and the chart has a waist on every size. Nothing here switches a product back to the weight.
  if (replace && next.size_by === 'waist' && hasWaistEverywhere(merged.sizes)) merged.size_by = 'waist'
  else if (next.size_by === 'waist' && merged.size_by !== 'waist') warnings.push(replace ? 'Chưa chọn size theo eo: mỗi size cần vòng eo.' : 'Nguồn ghi chọn size theo eo: nếu đúng, hãy tự chọn "Chọn size theo: Vòng eo".')
  if (merged.size_by === 'waist' && !hasWaistEverywhere(merged.sizes)) warnings.push('Bảng size thiếu vòng eo: điền vòng eo cho mỗi size hoặc đổi "Chọn size theo" trước khi lưu.')
  if (next.colors.length && (replace || !merged.colors.length)) merged.colors = [...next.colors]
  for (const key of ['material', 'shipping', 'notes'] as const) if (next[key] && (replace || !merged[key].trim())) merged[key] = next[key]
  for (const [key, value] of Object.entries(next.extras)) if (value && (replace || !merged.extras[key]?.trim())) merged.extras[key] = value
  return { description: nextDescription.trim() && (replace || !description.trim()) ? nextDescription : description, facts: merged, warnings }
}

export function productExportData(products: Product[], extra: Record<string, unknown> = {}) {
  return {
    schema: 'sarae.product-information', version: 1, exported_at: new Date().toISOString(),
    products: products.map(({ thumbnail_url: _thumbnail, ...product }) => product), ...extra,
  }
}

/** Only what the file has: a part the file leaves out keeps what the owner already wrote (a Q&A-only file keeps the size chart). */
export type ImportedInformation = { description?: string; facts?: ProductFacts; qa?: ShopQA[] }
type Target = Pick<Product, 'id' | 'tiktok_product_id'>

const record = (value: unknown): Record<string, unknown> | null => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : null
const text = (value: unknown) => typeof value === 'string' ? value : ''
const texts = (value: unknown) => Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []

/** The description, facts and Q&A of one product from a JSON file: this app's "Xuất JSON" file (the entry of this
 *  product, or its only entry) or a plain {description, facts, qa}. Only the shape is read here; the Core checks the
 *  values when the owner saves. Throws an Error with a message for the owner. */
export function productImportData(data: unknown, target: Target): ImportedInformation {
  const root = record(data)
  if (!root) throw new Error('File không phải thông tin sản phẩm (cần một đối tượng JSON).')
  let entry = root
  if (Array.isArray(root.products)) {
    const products = root.products.map(record).filter((item): item is Record<string, unknown> => !!item)
    const same = products.find(item => item.id === target.id || (!!target.tiktok_product_id && item.tiktok_product_id === target.tiktok_product_id))
    if (!same && products.length !== 1) throw new Error('Trong file không có sản phẩm này.')
    entry = same ?? products[0]
  }
  const tiktok = text(entry.tiktok_product_id)
  if (tiktok && target.tiktok_product_id && tiktok !== target.tiktok_product_id) throw new Error('File này là của sản phẩm TikTok khác.')
  if (!('description' in entry) && !('facts' in entry) && !('qa' in entry)) throw new Error('File không có mô tả, thông tin chi tiết hay hỏi đáp.')
  const facts = record(entry.facts) ?? {}
  const extras = record(facts.extras) ?? {}
  return {
    ...('description' in entry ? { description: text(entry.description) } : {}),
    ...(record(entry.facts) ? { facts: {
      sizes: Array.isArray(facts.sizes) ? facts.sizes.map(record).filter((row): row is Record<string, unknown> => !!row).map(row => ({
        size: text(row.size), note: text(row.note),
        weight_min: typeof row.weight_min === 'number' ? row.weight_min : null, weight_max: typeof row.weight_max === 'number' ? row.weight_max : null,
        height_min: typeof row.height_min === 'number' ? row.height_min : null, height_max: typeof row.height_max === 'number' ? row.height_max : null,
        // waist / bust columns (0.4.4) only when the file has them, as the core stores them
        ...Object.fromEntries((['waist_min', 'waist_max', 'bust_min', 'bust_max'] as const).filter(key => typeof row[key] === 'number').map(key => [key, row[key] as number])),
      })) : [],
      colors: texts(facts.colors), material: text(facts.material), shipping: text(facts.shipping), notes: text(facts.notes),
      extras: Object.fromEntries(Object.entries(extras).filter(([, value]) => typeof value === 'string')) as Record<string, string>,
      ...(facts.pre_order === true ? { pre_order: true } : {}),
      ...(facts.size_by === 'waist' ? { size_by: 'waist' as const } : {}),
    } } : {}),
    ...(Array.isArray(entry.qa) ? { qa: entry.qa.map(record).filter((item): item is Record<string, unknown> => !!item).map(item => ({ keywords: texts(item.keywords), answer: text(item.answer) })) } : {}),
  }
}
