def verified_census(census):
 missing=[name for name,value in census.items() if not value.get('available')]
 if census.get('leverage',{}).get('reported') is None:missing.append('leverage publication')
 if missing:raise RuntimeError('Defer integrity lifecycle, missing '+', '.join(missing))
 return census
