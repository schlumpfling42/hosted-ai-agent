import { error } from "@sveltejs/kit";
import { api, ApiError } from "./api.ts";
import { app } from "./app.svelte.ts";

type Parent = () => Promise<{ signedIn: boolean }>;

/** Gets a page's data. Returns null when nobody is signed in, and the layout shows the sign-in then. */
export const loadPage = <T>(parent: Parent, path: string) => loadWith(parent, () => api<T>(path));

/** The same for a page that has its own way to get the data. */
export async function loadWith<T>(parent: Parent, get: () => Promise<T>): Promise<T | null> {
  if (!(await parent()).signedIn) return null;
  try {
    return await get();
  } catch (problem) {
    if (!(problem instanceof ApiError)) throw problem;
    if (problem.status !== 401) error(problem.status, problem.message);
    app.fail(problem);
    return null;
  }
}
