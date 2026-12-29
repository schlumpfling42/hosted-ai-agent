export const size = (n: number) =>
  n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} KB` : `${(n / 1e6).toFixed(1)} MB`;

export const when = (date: string) =>
  new Date(date).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

/** Connector tools are named connector_1a2b3c__tool, so that two servers can offer the same tool. */
export const toolName = (name: string) => name.replace(/_[0-9a-f]{6}__/, ": ").replaceAll("_", " ");

export const downloadUrl = (id: string) => `/api/files/${id}/content`;
