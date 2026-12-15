/** Returns whether an enterprise edit dialog still belongs to the selected tenant. */
export function isEnterpriseEditCurrent(
  editEnterpriseId: string | null,
  selectedEnterpriseId: string | null,
): boolean {
  return editEnterpriseId !== null && editEnterpriseId === selectedEnterpriseId;
}
