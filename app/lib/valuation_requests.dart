import 'saved_valuation.dart';
import 'user_data_store.dart';

/// How another tab asks the Value tab to value something.
///
/// Watchlist and Saved both open companies, and both used to do it by
/// reaching straight into the valuation screen's private state - which
/// worked only because they were built inside it, as a pushed route. They
/// are siblings now, so the intimacy is gone and this replaces it.
///
/// Deliberately not a ChangeNotifier and not state. Nothing here is read;
/// it is a doorbell. The shell rings it and switches tabs, the Value tab
/// answers if it is mounted, and if it is not there is nothing to show
/// and nothing to do.
class ValuationRequests {
  void Function(String ticker)? _onCompany;
  void Function(SavedRef ref, LoadedSave loaded)? _onSave;
  void Function()? _onRefreshAllowance;

  /// Called by the Value tab when it mounts, and cleared when it goes.
  void attach({
    required void Function(String ticker) onCompany,
    required void Function(SavedRef ref, LoadedSave loaded) onSave,
    required void Function() onRefreshAllowance,
  }) {
    _onCompany = onCompany;
    _onSave = onSave;
    _onRefreshAllowance = onRefreshAllowance;
  }

  void detach() {
    _onCompany = null;
    _onSave = null;
    _onRefreshAllowance = null;
  }

  /// Value this company fresh.
  void openCompany(String ticker) => _onCompany?.call(ticker);

  /// Put a save's assumptions on the sliders and REVALUE.
  ///
  /// The figure is recomputed rather than recalled: the point of a save
  /// is the comparison with what the company is worth now, so recalling
  /// the stored number would answer the wrong question.
  void openSave(SavedRef ref, LoadedSave loaded) => _onSave?.call(ref, loaded);

  /// Ask the server what the allowance is now, spending none of it.
  void refreshAllowance() => _onRefreshAllowance?.call();
}
