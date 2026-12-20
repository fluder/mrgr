from copy import deepcopy


class QuerySet(dict):
    def __init__(self):
        super().__init__({"$and": []})

    def filter(self, query):
        qs = deepcopy(self)
        qs["$and"].append(query)
        return qs
