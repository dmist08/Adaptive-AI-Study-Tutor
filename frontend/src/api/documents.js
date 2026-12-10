import api from './client';
import { auth } from '../firebase';

export const getDocuments = async () => {
  const response = await api.get('/api/documents');
  return response.data;
};

export const deleteDocument = async (id) => {
  const response = await api.delete(`/api/documents/${id}`);
  return response.data;
};

export const getDocumentPdfUrl = async (docId) => {
  const currentUser = auth.currentUser;
  const token = currentUser ? await currentUser.getIdToken() : '';
  return `/api/documents/${docId}/pdf${token ? `?token=${encodeURIComponent(token)}` : ''}`;
};
