import type { Product, ProductFacts, SizeRow } from '../../services/studio'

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
