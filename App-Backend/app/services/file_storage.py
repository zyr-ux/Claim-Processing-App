class FileStorage:
 def save(self,uploaded_file,owner_id:str)->dict:
  # TODO actual MIME/signature, size, checksum, opaque object key; never trust client filename.
  raise NotImplementedError
