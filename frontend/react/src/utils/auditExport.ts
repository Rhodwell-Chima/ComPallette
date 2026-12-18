import type { AuditItem, Site } from '../types';

export interface AuditExportPayload {
  filename: string;
  content: string;
  mimeType: string;
  exportedCount: number;
  totalAvailable: number;
  truncated: boolean;
}

export function buildAuditExport(
  records: AuditItem[],
  totalAvailable: number,
  format: 'csv' | 'json',
  site?: Pick<Site, 'id' | 'code'>,
): AuditExportPayload {
  const timestamp = new Date().toISOString().replace(/[:.]/g, '-').slice(0, 19);
  const siteCode = site?.code ?? 'SITE';
  const filename = `audit-ledger-${siteCode}-${timestamp}.${format}`;
  const truncated = totalAvailable > records.length;

  if (format === 'json') {
    const content = JSON.stringify(
      {
        export_timestamp: new Date().toISOString(),
        site_id: site?.id ?? null,
        site_code: site?.code ?? null,
        exported_count: records.length,
        total_available: totalAvailable,
        truncated,
        records,
      },
      null,
      2,
    );
    return {
      filename,
      content,
      mimeType: 'application/json;charset=utf-8;',
      exportedCount: records.length,
      totalAvailable,
      truncated,
    };
  }

  const headers = ['ID', 'Timestamp', 'Site', 'Actor', 'Action', 'Details'];
  const rows = records.map((item) => [
    item.id,
    new Date(item.timestamp).toISOString(),
    item.site ?? '',
    `"${(item.actor || 'system').replace(/"/g, '""')}"`,
    `"${(item.action || '').replace(/"/g, '""')}"`,
    `"${(item.details || '').replace(/"/g, '""')}"`,
  ]);
  const content = [headers.join(','), ...rows.map((r) => r.join(','))].join('\r\n');
  return {
    filename,
    content,
    mimeType: 'text/csv;charset=utf-8;',
    exportedCount: records.length,
    totalAvailable,
    truncated,
  };
}

export function downloadExportPayload(payload: AuditExportPayload): void {
  const blob = new Blob([payload.content], { type: payload.mimeType });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = payload.filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
