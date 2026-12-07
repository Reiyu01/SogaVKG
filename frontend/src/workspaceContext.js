import { createContext } from 'react';

// Inside a project workspace the project bar and tabs already name the page,
// so page headers collapse into one slim row: a hint line plus the actions.
export const WorkspaceContext = createContext(false);
