import { error } from "@sveltejs/kit";
import { api, ApiError } from "./api.ts";
import { app } from "./app.svelte.ts";

/** Gets a page's data. Returns null when nobody is signed in, and the layout shows the sign-in then. */
export async function loadPage<T>(
  parent: () => Promise<{ signedIn: boolean }>,
  path: string,
): Promise<T | null> {
  if (!(await parent()).signedIn) return null;
  try {
    return await api<T>(path);
  } catch (problem) {
    if (!(problem instanceof ApiError)) throw problem;
    if (problem.status !== 401) error(problem.status, problem.message);
    app.fail(problem);
    return null;
  }
}
