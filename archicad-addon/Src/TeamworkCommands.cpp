#include "TeamworkCommands.hpp"
#include "ApiCompat.hpp"

#include "HashTable.hpp"
#include "PagedArray.hpp"

#include <map>

namespace Loriini {

namespace {

// Every object set Archicad's kits list, 26 to 30. One a version does not
// have is answered "unknown" rather than failing the rest, so the list can
// stay one list.
const char* const KnownObjectSets[] = {
	"LayerSettingsDialog", "PenTables", "FillTypes", "LineTypes", "Surfaces",
	"BuildingMaterials", "Composites", "Profiles", "ZoneCategories",
	"ClassificationsAndProperties", "ProjectInfo", "GeoLocation", "PreferencesDialog",
	"Favorites", "GraphicOverrides", "MEPSystems", "ModelViewOptions", "MarkupStyles",
	"OperationProfiles", "Cities", "IssueTags", "ProjectLibraryList",
};

const char* StatusName (API_LockableStatus status)
{
	switch (status) {
		case APILockableStatus_Free:			return "free";
		case APILockableStatus_Editable:		return "mine";
		case APILockableStatus_Locked:			return "others";
		case APILockableStatus_NotAvailable:	return "offline";
		case APILockableStatus_NotExist:
		default:								return "none";
	}
}

// The people behind user ids, each looked up once.
class Names {
public:
	GS::UniString Of (short userId)
	{
		auto found = known.find (userId);
		if (found != known.end ()) {
			return found->second;
		}
		GS::UniString name;
		if (Api::TeamworkGetUsernameFromId (userId, &name) != NoError) {
			name = GS::UniString ();
		}
		known[userId] = name;
		return name;
	}

	GS::ObjectState User (short userId)
	{
		return GS::ObjectState ("userId", static_cast<Int32> (userId), "userName", Of (userId));
	}

	GS::Array<GS::ObjectState> Users (const GS::PagedArray<short>& ids)
	{
		GS::Array<GS::ObjectState> users;
		for (UIndex i = 0; i < ids.GetSize (); ++i) {
			users.Push (User (ids[i]));
		}
		return users;
	}

private:
	std::map<short, GS::UniString> known;
};

API_Guid ReadGuid (const GS::ObjectState& from)
{
	GS::UniString text;
	if (!from.Get ("guid", text)) {
		GS::ObjectState inner;
		if (from.Get ("elementId", inner) || from.Get ("attributeId", inner) ||
			from.Get ("databaseId", inner) || from.Get ("navigatorItemId", inner)) {
			inner.Get ("guid", text);
		}
	}
	return text.IsEmpty () ? APINULLGuid : APIGuidFromString (text.ToCStr ().Get ());
}

GS::Array<API_Guid> ReadGuids (const GS::ObjectState& parameters, const char* name)
{
	GS::Array<GS::ObjectState> asked;
	parameters.Get (name, asked);
	GS::Array<API_Guid> guids;
	for (const GS::ObjectState& one : asked) {
		const API_Guid guid = ReadGuid (one);
		if (guid != APINULLGuid) {
			guids.Push (guid);
		}
	}
	return guids;
}

// The object sets asked for, or every one known when none is named.
GS::Array<GS::UniString> ReadObjectSets (const GS::ObjectState& parameters, bool allWhenAbsent)
{
	GS::Array<GS::UniString> names;
	if (!parameters.Contains ("objectSets") && allWhenAbsent) {
		for (const char* name : KnownObjectSets) {
			names.Push (GS::UniString (name));
		}
		return names;
	}
	parameters.Get ("objectSets", names);
	return names;
}

// One lockable as it stands now.
GS::ObjectState LockableState (const API_Guid& guid, Names& names)
{
	GS::PagedArray<short> holders;
	const API_LockableStatus status = Api::TeamworkGetLockableStatus (guid, &holders);
	GS::ObjectState state;
	state.Add ("status", GS::UniString (StatusName (status)));
	state.Add ("holders", names.Users (holders));
	state.Add ("canModify", Api::TeamworkHasDeleteModifyRight (guid));
	return state;
}

GS::ObjectState ElementState (const API_Guid& guid, Names& names)
{
	GS::ObjectState state = LockableState (guid, names);
	state.Add ("guid", APIGuidToString (guid));
	API_Elem_Head head = {};
	head.guid = guid;
	if (ACAPI_Element_GetHeader (&head) == NoError) {
		state.Add ("exists", true);
		// The member who has it: 0 when nobody does. Kept beside the
		// lockable status because which of the two Archicad fills in for an
		// element is not written down, and the Python side reads both.
		state.Add ("ownerId", static_cast<Int32> (head.userId));
		if (head.userId > 0) {
			state.Add ("ownerName", names.Of (head.userId));
		}
		state.Add ("lockId", static_cast<Int32> (head.lockId));
	} else {
		state.Add ("exists", false);
	}
	return state;
}

GS::ObjectState HotlinkState (Names& names)
{
	short owner = 0;
	GS::ObjectState state;
	const GSErrCode err = Api::TeamworkGetHotlinkCacheManagementOwner (&owner);
	state.Add ("ownerId", static_cast<Int32> (err == NoError ? owner : 0));
	if (err == NoError && owner > 0) {
		state.Add ("ownerName", names.Of (owner));
	}
	if (err != NoError) {
		state.Add ("code", static_cast<Int32> (err));
	}
	return state;
}

// The answer for a project that is not a Teamwork project: the same shape,
// with nothing to reserve, so the caller can stop asking.
GS::ObjectState NotTeamwork ()
{
	GS::ObjectState result = Succeeded ();
	result.Add ("isTeamwork", false);
	result.Add ("isOnline", false);
	return result;
}

// What reserving or releasing one lockable came to.
GS::ObjectState LockableAction (const API_Guid& guid, bool reserve, Names& names)
{
	GS::PagedArray<short> before;
	const API_LockableStatus was = Api::TeamworkGetLockableStatus (guid, &before);
	GS::ObjectState state;
	GS::UniString result;
	GSErrCode err = NoError;
	if (reserve) {
		if (was == APILockableStatus_Editable) {
			result = "already";
		} else if (was == APILockableStatus_Locked) {
			// Somebody else's, and Archicad would only refuse: reported with
			// their name, never asked for over them.
			result = "held";
		} else if (was == APILockableStatus_NotAvailable) {
			result = "offline";
		} else if (was == APILockableStatus_Free && !Api::TeamworkHasDeleteModifyRight (guid)) {
			// Asked only of a free set: of a guid Archicad does not know as a
			// lockable the right means nothing, and the reservation is tried.
			result = "denied";
		} else {
			GS::PagedArray<short> conflicts;
			err = Api::TeamworkReserveLockable (guid, &conflicts);
			const API_LockableStatus now = Api::TeamworkGetLockableStatus (guid, nullptr);
			if (now == APILockableStatus_Editable) {
				result = "reserved";
			} else if (!conflicts.IsEmpty () || now == APILockableStatus_Locked) {
				result = "held";
			} else if (was == APILockableStatus_NotExist && err == APIERR_BADID) {
				result = "unknown";
			} else {
				result = "failed";
			}
		}
	} else {
		if (was != APILockableStatus_Editable) {
			result = "notMine";
		} else {
			err = Api::TeamworkReleaseLockable (guid);
			result = Api::TeamworkGetLockableStatus (guid, nullptr) == APILockableStatus_Editable ? "failed" : "released";
		}
	}
	state.Add ("result", result);
	GS::PagedArray<short> holders;
	const API_LockableStatus now = Api::TeamworkGetLockableStatus (guid, &holders);
	state.Add ("status", GS::UniString (StatusName (now)));
	state.Add ("holders", names.Users (holders));
	if (err != NoError) {
		state.Add ("code", static_cast<Int32> (err));
	}
	return state;
}

GS::Array<GS::ObjectState> ObjectSetActions (const GS::Array<GS::UniString>& asked, bool reserve, Names& names)
{
	GS::Array<GS::ObjectState> answers;
	for (const GS::UniString& name : asked) {
		const API_Guid guid = Api::TeamworkFindLockableObjectSet (name);
		GS::ObjectState state;
		if (guid == APINULLGuid) {
			state.Add ("result", GS::UniString ("unknown"));
			state.Add ("status", GS::UniString ("none"));
			state.Add ("holders", GS::Array<GS::ObjectState> ());
		} else {
			state = LockableAction (guid, reserve, names);
		}
		state.Add ("name", name);
		answers.Push (state);
	}
	return answers;
}

GS::Array<GS::ObjectState> IdActions (const GS::Array<API_Guid>& asked, bool reserve, Names& names)
{
	GS::Array<GS::ObjectState> answers;
	for (const API_Guid& guid : asked) {
		GS::ObjectState state = LockableAction (guid, reserve, names);
		state.Add ("guid", APIGuidToString (guid));
		answers.Push (state);
	}
	return answers;
}

GS::ObjectState ReserveElementsState (const GS::Array<API_Guid>& elements, Names& names)
{
	GS::HashTable<API_Guid, short> conflicts;
	const GSErrCode err = Api::TeamworkReserveElements (elements, &conflicts);
	GS::ObjectState state;
	state.Add ("asked", static_cast<Int32> (elements.GetSize ()));
	GS::Array<GS::ObjectState> refused;
	for (const auto& kv : conflicts) {
#ifdef ServerMainVers_2800
		const API_Guid& guid = kv.key;
		const short userId = kv.value;
#else
		const API_Guid& guid = *kv.key;
		const short userId = *kv.value;
#endif
		GS::ObjectState one = names.User (userId);
		one.Add ("guid", APIGuidToString (guid));
		refused.Push (one);
	}
	state.Add ("conflicts", refused);
	state.Add ("reserved", static_cast<Int32> (elements.GetSize () - refused.GetSize ()));
	if (err != NoError) {
		state.Add ("code", static_cast<Int32> (err));
	}
	return state;
}

GS::ObjectState HotlinkAction (bool reserve, Names& names)
{
	GS::ObjectState state;
	if (reserve) {
		short conflict = 0;
		const GSErrCode err = Api::TeamworkReserveHotlinkCacheManagement (&conflict);
		if (err == NoError) {
			state.Add ("result", GS::UniString ("reserved"));
		} else {
			state.Add ("result", GS::UniString (conflict > 0 ? "held" : "failed"));
			state.Add ("code", static_cast<Int32> (err));
		}
		if (conflict > 0) {
			GS::Array<GS::ObjectState> holders;
			holders.Push (names.User (conflict));
			state.Add ("holders", holders);
		}
	} else {
		const GSErrCode err = Api::TeamworkReleaseHotlinkCacheManagement ();
		state.Add ("result", GS::UniString (err == NoError ? "released" : "failed"));
		if (err != NoError) {
			state.Add ("code", static_cast<Int32> (err));
		}
	}
	return state;
}

GS::ObjectState Act (const GS::ObjectState& parameters, bool reserve)
{
	if (!Api::TeamworkHasConnection ()) {
		return NotTeamwork ();
	}
	Names names;
	GS::ObjectState result = Succeeded ();
	result.Add ("isTeamwork", true);
	result.Add ("isOnline", Api::TeamworkIsOnline ());
	result.Add ("objectSets", ObjectSetActions (ReadObjectSets (parameters, false), reserve, names));
	result.Add ("ids", IdActions (ReadGuids (parameters, "ids"), reserve, names));

	const GS::Array<API_Guid> elements = ReadGuids (parameters, "elements");
	if (!elements.IsEmpty ()) {
		if (reserve) {
			result.Add ("elements", ReserveElementsState (elements, names));
		} else {
			const GSErrCode err = Api::TeamworkReleaseElements (elements);
			GS::ObjectState state;
			state.Add ("asked", static_cast<Int32> (elements.GetSize ()));
			state.Add ("result", GS::UniString (err == NoError ? "released" : "failed"));
			if (err != NoError) {
				state.Add ("code", static_cast<Int32> (err));
			}
			result.Add ("elements", state);
		}
	}

	bool hotlinks = false;
	if (parameters.Get ("hotlinks", hotlinks) && hotlinks) {
		result.Add ("hotlinks", HotlinkAction (reserve, names));
	}
	return result;
}

const char* const ActionSchema = R"({
	"type": "object",
	"properties": {
		"objectSets": { "type": "array", "items": { "type": "string" } },
		"ids": { "type": "array", "items": { "type": "object" } },
		"elements": { "type": "array", "items": { "type": "object" } },
		"hotlinks": { "type": "boolean" }
	},
	"additionalProperties": false
})";

const char* const AnswerSchema = R"({
	"type": "object",
	"properties": {
		"success": { "type": "boolean" },
		"isTeamwork": { "type": "boolean" },
		"isOnline": { "type": "boolean" },
		"objectSets": { "type": "array" },
		"ids": { "type": "array" },
		"elements": {},
		"hotlinks": { "type": "object" },
		"error": { "type": "object" }
	}
})";

}		// namespace


// -- GetTeamworkStatus --------------------------------------------------------

GS::String GetTeamworkStatusCommand::GetName () const		{ return "GetTeamworkStatus"; }

GS::Optional<GS::UniString> GetTeamworkStatusCommand::GetInputParametersSchema () const
{
	return GS::UniString (ActionSchema);
}

GS::Optional<GS::UniString> GetTeamworkStatusCommand::GetResponseSchema () const
{
	return GS::UniString (AnswerSchema);
}

GS::ObjectState GetTeamworkStatusCommand::Execute (const GS::ObjectState& parameters,
												   GS::ProcessControl& /*processControl*/) const
{
	if (!Api::TeamworkHasConnection ()) {
		return NotTeamwork ();
	}
	Names names;
	GS::ObjectState result = Succeeded ();
	result.Add ("isTeamwork", true);
	result.Add ("isOnline", Api::TeamworkIsOnline ());

	GS::Array<GS::ObjectState> sets;
	for (const GS::UniString& name : ReadObjectSets (parameters, true)) {
		const API_Guid guid = Api::TeamworkFindLockableObjectSet (name);
		GS::ObjectState state;
		if (guid == APINULLGuid) {
			state.Add ("status", GS::UniString ("unknown"));
			state.Add ("holders", GS::Array<GS::ObjectState> ());
			state.Add ("canModify", false);
		} else {
			state = LockableState (guid, names);
		}
		state.Add ("name", name);
		sets.Push (state);
	}
	result.Add ("objectSets", sets);

	GS::Array<GS::ObjectState> ids;
	for (const API_Guid& guid : ReadGuids (parameters, "ids")) {
		GS::ObjectState state = LockableState (guid, names);
		state.Add ("guid", APIGuidToString (guid));
		ids.Push (state);
	}
	result.Add ("ids", ids);

	GS::Array<GS::ObjectState> elements;
	for (const API_Guid& guid : ReadGuids (parameters, "elements")) {
		elements.Push (ElementState (guid, names));
	}
	result.Add ("elements", elements);

	result.Add ("hotlinks", HotlinkState (names));
	return result;
}


// -- ReserveTeamwork ----------------------------------------------------------

GS::String ReserveTeamworkCommand::GetName () const		{ return "ReserveTeamwork"; }

GS::Optional<GS::UniString> ReserveTeamworkCommand::GetInputParametersSchema () const
{
	return GS::UniString (ActionSchema);
}

GS::Optional<GS::UniString> ReserveTeamworkCommand::GetResponseSchema () const
{
	return GS::UniString (AnswerSchema);
}

GS::ObjectState ReserveTeamworkCommand::Execute (const GS::ObjectState& parameters,
												 GS::ProcessControl& /*processControl*/) const
{
	return Act (parameters, true);
}


// -- ReleaseTeamwork ----------------------------------------------------------

GS::String ReleaseTeamworkCommand::GetName () const		{ return "ReleaseTeamwork"; }

GS::Optional<GS::UniString> ReleaseTeamworkCommand::GetInputParametersSchema () const
{
	return GS::UniString (ActionSchema);
}

GS::Optional<GS::UniString> ReleaseTeamworkCommand::GetResponseSchema () const
{
	return GS::UniString (AnswerSchema);
}

GS::ObjectState ReleaseTeamworkCommand::Execute (const GS::ObjectState& parameters,
												 GS::ProcessControl& /*processControl*/) const
{
	return Act (parameters, false);
}

}		// namespace Loriini
