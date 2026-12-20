def _from_doc(cls, data):
    return data and cls(id=data["_id"], **{k: v for k, v in data.items() if k != "_id"})
