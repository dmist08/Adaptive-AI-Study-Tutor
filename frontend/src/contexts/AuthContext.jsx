import React, { createContext, useContext, useState, useEffect, useCallback, useRef } from 'react';
import {
  GoogleAuthProvider,
  onAuthStateChanged,
  signInWithEmailAndPassword,
  signInWithPopup,
  createUserWithEmailAndPassword,
  sendEmailVerification,
  sendPasswordResetEmail,
  signOut,
} from 'firebase/auth';
import { auth } from '../firebase';
import * as authApi from '../api/auth';

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);
  const sync = useRef(null);

  const syncUserWithBackend = useCallback((firebaseUser) => {
    // The credential handler and auth listener can receive the same sign-in.
    if (sync.current?.firebaseUser === firebaseUser) return sync.current.promise;

    const promise = (async () => {
      let profile;
      try {
        profile = await authApi.syncUser();
      } catch (error) {
        console.warn('Could not sync the account. Using the sign-in profile.', error);
      }

      const fullUser = {
        id: profile?.id || firebaseUser.uid,
        email: firebaseUser.email,
        role: profile?.role || 'customer',
        name: profile?.name || firebaseUser.displayName || '',
        username: profile?.username || firebaseUser.email?.split('@')[0] || 'user',
        standard: profile?.standard || '',
        school: profile?.school || '',
        firebaseUid: firebaseUser.uid,
      };
      if (auth.currentUser === firebaseUser) setUser(fullUser);
      if (!profile && sync.current?.firebaseUser === firebaseUser) sync.current = null;
      return fullUser;
    })();
    sync.current = { firebaseUser, promise };
    return promise;
  }, []);

  useEffect(() => {
    let active = true;
    const unsubscribe = onAuthStateChanged(auth, async (firebaseUser) => {
      if (firebaseUser) {
        await syncUserWithBackend(firebaseUser);
      } else {
        sync.current = null;
        setUser(null);
      }

      if (active && auth.currentUser === firebaseUser) setLoading(false);
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, [syncUserWithBackend]);

  const authenticate = useCallback(async (getCredential) => {
    setLoading(true);
    try {
      const credential = await getCredential();
      return await syncUserWithBackend(credential.user);
    } finally {
      setLoading(false);
    }
  }, [syncUserWithBackend]);

  const login = (email, password) => authenticate(() => signInWithEmailAndPassword(auth, email, password));
  const loginWithGoogle = () => authenticate(() => signInWithPopup(auth, new GoogleAuthProvider()));
  const register = (email, password) => authenticate(async () => {
    const credential = await createUserWithEmailAndPassword(auth, email, password);
    try {
      await sendEmailVerification(credential.user);
    } catch (error) {
      console.warn('Could not send verification email:', error);
    }
    return credential;
  });

  const logout = async () => {
    setLoading(true);
    try {
      await signOut(auth);
      setUser(null);
    } finally {
      setLoading(false);
    }
  };

  const updateUserProfile = async (profileData) => {
    const updated = await authApi.updateProfile(profileData);
    setUser((previous) => previous?.firebaseUid === user.firebaseUid ? {
      ...previous,
      name: updated.name,
      username: updated.username,
      standard: updated.standard,
      school: updated.school,
    } : previous);
    return updated;
  };

  const value = {
    user,
    loading,
    login,
    loginWithGoogle,
    register,
    resetPassword: (email) => sendPasswordResetEmail(auth, email),
    updateUserProfile,
    logout,
    isAdmin: user?.role === 'admin',
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error('useAuth must be used within an AuthProvider');
  return context;
}
