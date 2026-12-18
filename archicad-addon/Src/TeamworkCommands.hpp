// What a Teamwork project lets this add-on write, and taking it (D247).
//
// In a Teamwork (BIMcloud) project a write lands only on what the user has
// reserved: layers and layer combinations, pen sets, surfaces, properties --
// each a "lockable object set" -- and every element. Archicad answers anything
// else with APIERR_NOTMINE, -2130312910. Tapir reserves elements and nothing
// more, so a run that made a layer combination or a pen set needed somebody
// to have opened the dialog and reserved it by hand, and failed half way
// when nobody had (Darlinghurst, 17 December 2026: the ground's combination
// refused, and the stack's pen set made in the office's colours instead).
//
//   GetTeamworkStatus    Teamwork or not, online or not, and for each object
//                        set, element or other lockable asked about: free,
//                        reserved by this user, or by whom else -- by name --
//                        and whether this user's role may edit it at all.
//                        Reads only.
//
//   ReserveTeamwork      Reserves object sets by Archicad's identifier
//                        ("LayerSettingsDialog", "PenTables", ...), elements,
//                        any other lockable by its guid, and the Hotlink
//                        management. What somebody else holds is reported
//                        with their name, never taken; no dialog is shown.
//
//   ReleaseTeamwork      Gives back what was reserved. Archicad sends an
//                        object set's changes to the server as it releases
//                        it, so this is a send, and the Python side never
//                        calls it unasked.
//
// Views and layouts are not lockables the API reaches: Archicad's own
// navigator reservations have no call. A guid given under `ids` is tried as
// a lockable all the same, and what Archicad says of it is reported, which
// is how anything the kit does not list can be found out on a real project.

#if !defined (LORIINI_TEAMWORKCOMMANDS_HPP)
#define LORIINI_TEAMWORKCOMMANDS_HPP

#pragma once

#include "Support.hpp"

namespace Loriini {

#define LORIINI_COMMAND(ClassName)                                                          \
	class ClassName : public Command {                                                      \
	public:                                                                                 \
		virtual GS::String					GetName () const override;                      \
		virtual GS::Optional<GS::UniString>	GetInputParametersSchema () const override;     \
		virtual GS::Optional<GS::UniString>	GetResponseSchema () const override;            \
		virtual GS::ObjectState				Execute (const GS::ObjectState& parameters,     \
													 GS::ProcessControl& processControl) const override; \
	};

LORIINI_COMMAND (GetTeamworkStatusCommand)
LORIINI_COMMAND (ReserveTeamworkCommand)
LORIINI_COMMAND (ReleaseTeamworkCommand)

#undef LORIINI_COMMAND

}		// namespace Loriini

#endif
