import { createContext, useContext } from 'react';

export const AuthContext = createContext();
export const MeContext = createContext();
export const PermissionContext = createContext();
export const ThemeContext = createContext();

export const useMe = () => useContext(MeContext);
export const usePermissions = () => useContext(PermissionContext);
