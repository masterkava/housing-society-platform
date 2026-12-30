const KEY = "hsp.view";

export const kept = async (): Promise<string | null> => localStorage.getItem(KEY);
export const keep = async (text: string): Promise<void> => localStorage.setItem(KEY, text);
